def cny_in_usd(amount, rate):
    if amount == 0:
        return 0.0
    return None if rate is None else amount * rate


def run_total_usd(run):
    converted = cny_in_usd(run["cost_cny"], run["cny_usd_rate"])
    return None if converted is None else run["cost_usd"] + converted


def reported_run_usd(run):
    return run["cost_usd"] + (cny_in_usd(run["cost_cny"], run["cny_usd_rate"]) or 0)


def expense_amount_usd(expense):
    if expense["currency"] == "USD":
        return expense["amount"]
    return cny_in_usd(expense["amount"], expense["usd_rate"])


def public_expense(expense):
    return {**expense, "amount_usd": expense_amount_usd(expense)}
