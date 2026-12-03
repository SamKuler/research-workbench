import message from '@/utils/message'
import { MIME_MAP } from '@/configs/mime'
import { readFileDataURL } from '@/utils/file'
import useCreateElement from './useCreateElement'
import useImport from './useImport'

export default () => {
  const { createImageElement, createVideoElement, createAudioElement } = useCreateElement()
  const { importSpecificFile, importPPTXFile } = useImport()

  const pasteDataTransfer = (dataTransfer: DataTransfer) => {
    const dataItems = dataTransfer.items
    const dataTransferFirstItem = dataItems[0]

    // 检查事件对象中是否存在有效文件，存在则插入对应数据，否则可继续检查是否存在文字
    let isFile = false

    for (const item of dataItems) {
      if (item.kind === 'file') {
        if (item.type.indexOf('image') !== -1) {
          const imageFile = item.getAsFile()
          if (imageFile) {
            readFileDataURL(imageFile).then(dataURL => createImageElement(dataURL))
            isFile = true
          }
        }
        else if (item.type.indexOf('video') !== -1) {
          const videoFile = item.getAsFile()
          if (videoFile) {
            readFileDataURL(videoFile)
              .then(src => createVideoElement(src, MIME_MAP[videoFile.type]))
              .catch(() => message.error('读取视频失败'))
            isFile = true
          }
        }
        else if (item.type.indexOf('audio') !== -1) {
          const audioFile = item.getAsFile()
          if (audioFile) {
            readFileDataURL(audioFile)
              .then(src => createAudioElement(src, MIME_MAP[audioFile.type]))
              .catch(() => message.error('读取音频失败'))
            isFile = true
          }
        }
      }
    }

    if (!isFile && dataTransferFirstItem && dataTransferFirstItem.kind === 'file') {
      if (!isFile && dataTransferFirstItem.type === 'application/vnd.openxmlformats-officedocument.presentationml.presentation') {
        const pptxFile = dataTransferFirstItem.getAsFile()
        if (pptxFile) {
          importPPTXFile([pptxFile])
          isFile = true
        }
      }
      else if (!isFile) {
        const unknownFile = dataTransferFirstItem.getAsFile()

        if (unknownFile && unknownFile.name) {
          const ext = unknownFile.name.split('.').pop() || ''

          if (ext === 'pptist') {
            importSpecificFile([unknownFile])
            isFile = true
          }
        }
      }
    }

    return { isFile, dataTransferFirstItem }
  }

  return {
    pasteDataTransfer,
  }
}