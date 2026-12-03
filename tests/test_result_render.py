import base64
from io import BytesIO
from uuid import uuid4
from xml.etree import ElementTree as ET

import numpy as np
import pytest
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.path import Path as PlotPath
from PIL import Image, UnidentifiedImageError

from workbench.result_render import render_result

SVG = "{http://www.w3.org/2000/svg}"
XLINK = "{http://www.w3.org/1999/xlink}"


@pytest.fixture
def figures(monkeypatch):
    captured = []
    save = Figure.savefig

    def record(figure, *args, **kwargs):
        captured.append(figure)
        return save(figure, *args, **kwargs)

    monkeypatch.setattr(Figure, "savefig", record)
    return captured


def result(kind, payload, title="实验结果"):
    return {"kind": kind, "payload": payload, "title": title, "revision": 3,
            "status": "final", "created_at": "2026-12-03T01:02:03Z"}


def texts(figure):
    return "\n".join(text.get_text() for text in figure.texts)


@pytest.mark.parametrize("kind,payload", [
    ("metrics", {"values": {"accuracy": .9, "latency": None}, "units": {"latency": "ms"},
                 "directions": {"accuracy": "maximize", "latency": "minimize"}}),
    ("table", {"columns": [{"key": "a", "type": "number"}], "rows": [{"a": None}, {"a": 0}]}),
    ("chart", {"chart_type": "line", "series": [{"name": "loss", "points": [{"x": 0, "y": 1}]}]}),
    ("text", {"text": "# 试验\n<script>alert('x')</script>\n$x$ & <tag>", "format": "markdown"}),
    ("file", {"artifact_id": str(uuid4()), "artifact": {"name": "<script>.html", "size": 2048,
             "mime": "text/html"}, "caption": "实验附件"}),
])
def test_snapshots_are_valid_self_contained_svg(kind, payload, tmp_path, figures):
    document = ET.fromstring(render_result(result(kind, payload, "<script>&实验\x00"), tmp_path))
    assert document.tag == SVG + "svg"
    assert document.find(SVG + "title").text == "<script>&实验\ufffd"
    assert document.findall(".//" + SVG + "path")
    assert not document.findall(".//" + SVG + "script")
    assert not document.findall(".//" + SVG + "foreignObject")
    for element in document.iter():
        for key, value in element.attrib.items():
            assert not key.startswith("on")
            if key.endswith("href"):
                assert value.startswith(("#", "data:image/png;base64,"))
    if kind == "metrics":
        assert "accuracy: 0.9" in texts(figures[0])
        assert "↑ maximize" in texts(figures[0])
        assert "latency: N/A ms" in texts(figures[0])
        assert "↓ minimize" in texts(figures[0])
    if kind == "file":
        assert "2 KiB" in texts(figures[0])
        assert "<script>.html" in texts(figures[0])
    if kind == "text":
        assert "$x$ & <tag>" in texts(figures[0])


@pytest.mark.parametrize("chart_type", ["line", "bar", "scatter"])
def test_chart_missing_values_are_not_zero(chart_type, tmp_path, figures):
    payload = {"chart_type": chart_type, "series": [{"name": "loss", "points": [
        {"x": 1, "y": 2}, {"x": 2, "y": None}, {"x": 3, "y": 4}]}]}
    render_result(result("chart", payload), tmp_path)
    axes = figures[0].axes[0]
    if chart_type == "line":
        line = axes.lines[0]
        assert np.isnan(line.get_ydata()[1])
        segments = list(line.get_path().iter_segments(remove_nans=True))
        assert [code for _, code in segments] == [PlotPath.MOVETO, PlotPath.MOVETO]
    elif chart_type == "bar":
        assert np.isnan(axes.patches[1].get_height())
    else:
        assert axes.collections[0].get_offsets().mask[1].all()


def test_categorical_series_share_positions_and_bars_are_grouped(tmp_path, figures):
    payload = {"chart_type": "bar", "series": [
        {"name": "A", "points": [{"x": "甲", "y": 1}, {"x": "乙", "y": 2}]},
        {"name": "B", "points": [{"x": "乙", "y": 3}, {"x": "甲", "y": 4}]}]}
    render_result(result("chart", payload), tmp_path)
    bars = figures[0].axes[0].patches
    centers = [bar.get_x() + bar.get_width() / 2 for bar in bars]
    assert centers == pytest.approx([-.2, .8, 1.2, .2])


def test_table_excerpt_and_missing_values(tmp_path, figures):
    payload = {"columns": [{"key": str(i), "type": "string"} for i in range(10)],
               "rows": [{"0": None, "1": "a" * 200} for _ in range(50)]}
    render_result(result("table", payload), tmp_path)
    visible = texts(figures[0])
    assert "Rows: 18 of 50" in visible
    assert "Columns: 8 of 10" in visible
    assert "N/A" in visible
    assert "Excerpt" in visible
    assert "Abbreviated cells: 18" in visible


def test_long_text_excerpt_reports_total(tmp_path, figures):
    render_result(result("text", {"text": "内容\n" * 100}), tmp_path)
    assert "45 of 101 wrapped lines" in texts(figures[0])
    assert "300 characters total" in texts(figures[0])


def test_long_title_is_complete_and_fits_snapshot(tmp_path, figures):
    title = "W" * 140 + "中文完整标题" * 15 + "尾部"
    root = ET.fromstring(render_result(result("metrics", {"values": {"v": 1}}, title), tmp_path))
    figure = figures[0]
    assert root.find(SVG + "title").text == title
    assert figure.texts[0].get_text().replace("\n", "") == title
    canvas = FigureCanvasAgg(figure)
    canvas.draw()
    box = figure.texts[0].get_window_extent(canvas.get_renderer())
    assert box.x0 >= 0 and box.x1 < figure.bbox.x1
    assert box.y0 > figure.texts[1].get_window_extent(canvas.get_renderer()).y1


@pytest.mark.parametrize("image_format", ["PNG", "JPEG"])
def test_image_is_embedded_as_decodable_png(image_format, tmp_path):
    artifact_id = str(uuid4())
    Image.new("RGB", (24, 12), (200, 10, 20)).save(tmp_path / artifact_id, format=image_format)
    root = ET.fromstring(render_result(result("image", {"artifact_id": artifact_id,
                                           "caption": "图片结果"}), tmp_path))
    image = root.find(".//" + SVG + "image")
    content = image.attrib[XLINK + "href"]
    assert content.startswith("data:image/png;base64,")
    with Image.open(BytesIO(base64.b64decode(content.split(",", 1)[1]))) as embedded:
        assert embedded.format == "PNG"
        assert embedded.width > embedded.height


def test_image_rejects_active_content_and_path_escape(tmp_path):
    artifact_id = str(uuid4())
    (tmp_path / artifact_id).write_text("<svg><script>alert(1)</script></svg>")
    with pytest.raises(UnidentifiedImageError):
        render_result(result("image", {"artifact_id": artifact_id}), tmp_path)
    with pytest.raises(ValueError):
        render_result(result("image", {"artifact_id": "../../secrets"}), tmp_path)
