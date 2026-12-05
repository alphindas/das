"""calculate and convert. No network: the exchange-rate fetch is replaced."""

import json
import time

import pytest
import requests

from backend import config
from backend.brain.live_state import lookup_note, without_old_answers
from backend.tools import calc
from backend.tools.base import ToolError, validate_args
from backend.tools.executor import Executor, ToolContext


# ---------- sums ----------
@pytest.mark.parametrize("expression, answer", [
    ("2+3*4", 14), ("(2+3)*4", 20), ("10-4-3", 3), ("7/2", 3.5), ("17 % 5", 2), ("2**10", 1024),
    ("2^10", 1024), ("-3+5", 2), ("sqrt(144)", 12), ("2450*18/100", 441), ("2,450 × 2", 4900),
    ("1,00,000 ÷ 4", 25000), ("2.5 lakh * 2", 500_000), ("1 crore 20 lakh + 5", 12_000_005),
    ("3 thousand + 1 million", 1_003_000), ("2 ലക്ഷം / 2", 100_000), ("1 crore and 5 lakhs", 10_500_000),
])
def test_sums(expression, answer):
    assert calc.work_out(expression) == pytest.approx(answer)


@pytest.mark.parametrize("expression", [
    "__import__('os').system('echo hi')", "open('x')", "a+1", "(1).__class__", "lambda: 1",
    "sqrt(1, 2, x=3)", "abs(-1)", "[1,2]", "'a'*5", "True+1", "1 if 2 else 3", "1 < 2", "1 // 2",
    "2 << 40", "", "18% of 2450", "(" * 150 + "1" + ")" * 150,
])
def test_anything_but_a_sum_is_refused(expression):
    with pytest.raises(ToolError):
        calc.work_out(expression)


@pytest.mark.parametrize("expression, part", [
    ("2**101", "power"), ("((10**100)**100)**100", "too big"), ("10**100*10", "too big"),
    ("1/0", "zero"), ("sqrt(-1)", "not a sum"), ("(-8)**0.5", "not an ordinary number"),
    ("1e308*1e308", "too big"), ("1+" * 200 + "1", "too long"),
])
def test_limits(expression, part):
    with pytest.raises(ToolError, match=part):
        calc.work_out(expression)


def test_the_answer_reads_back_the_sum_and_names_lakh():
    assert calc.calculate("2450*18/100") == "2450*18/100 = 441"
    assert calc.calculate("0.1+0.2") == "0.1+0.2 = 0.3"
    assert calc.calculate("1/3") == "1/3 = 0.3333"
    assert calc.calculate("4*90000") == "4*90000 = 360000 (3.6 lakh)"
    assert calc.calculate("25000000") == "25000000 = 25000000 (2.5 crore)"


# ---------- units ----------
@pytest.mark.parametrize("value, source, target, answer", [
    (2, "acres", "cents", "2 acres = 200 cents."),
    (10, "km", "miles", "10 km = 6.2137 miles."),
    (1, "feet", "inches", "1 feet = 12 inches."),
    (100, "celsius", "fahrenheit", "100 celsius = 212 fahrenheit."),
    (32, "°F", "C", "32 °F = 0 C."),
    (2, "kg", "g", "2 kg = 2000 g."),
    (1, "GB", "MB", "1 GB = 1024 MB."),
    (90, "minutes", "hours", "90 minutes = 1.5 hours."),
    ("1000", "sq ft", "square metres", "1000 sq ft = 92.903 square metres."),
])
def test_units(value, source, target, answer):
    assert calc.convert(value, source, target) == answer


def test_unknown_or_mismatched_units_are_refused():
    for source, target in (("kg", "km"), ("blorps", "km"), ("km", "INR")):
        with pytest.raises(ToolError):
            calc.convert(1, source, target)


def test_a_value_may_be_a_number_or_words():
    parameters = next(t for t in calc.TOOLS if t.name == "convert").parameters
    for value in (100, 2.5, "2 lakh"):
        assert validate_args(parameters, {"value": value, "from_unit": "m", "to_unit": "km"})["value"] == value
    for value in (True, None, ["1"]):
        with pytest.raises(ToolError):
            validate_args(parameters, {"value": value, "from_unit": "m", "to_unit": "km"})
    assert calc.convert("2 lakh", "m", "km") == "200000 (2 lakh) m = 200 km."


# ---------- money ----------
RATES = {"USD": 1.0, "INR": 90.0, "AED": 3.6, "GBP": 0.8, "SAR": 3.75}


def table(age_days=0.0, next_in=3600):
    now = time.time()
    return {"fetched": now - age_days * 86400, "updated": now - age_days * 86400,
            "next": now - age_days * 86400 + next_in, "rates": RATES}


@pytest.fixture
def service(monkeypatch):
    """The rate service. service["up"] = False: no internet."""
    state = {"up": True, "calls": 0}

    def fetch():
        state["calls"] += 1
        if not state["up"]:
            raise requests.ConnectionError("down")
        return table()

    monkeypatch.setattr(calc, "_fetch_rates", fetch)
    return state


def save(rates):
    config.FX_CACHE_FILE.write_text(json.dumps(rates), encoding="utf-8")


def test_money_is_converted_and_the_rate_date_said(service):
    out = calc.convert(100, "dirhams", "rupees")
    assert out.startswith("100 AED = 2500 INR. That's using the exchange rate of ")
    assert calc.convert(10, "pounds", "INR").startswith("10 GBP = 1125 INR")
    assert calc.convert(1, "usd", "sar").startswith("1 USD = 3.75 SAR")
    assert service["calls"] == 1                      # cached after the first
    assert json.loads(config.FX_CACHE_FILE.read_text(encoding="utf-8"))["rates"] == RATES


def test_pounds_are_weight_between_weights(service):
    assert calc.convert(1, "pounds", "kg") == "1 pounds = 0.4536 kg."
    assert service["calls"] == 0


def test_rates_are_kept_at_least_twelve_hours(service):
    save(table(age_days=0.3, next_in=10))             # "next update" passed, but 7 hours old
    calc.convert(1, "USD", "INR")
    assert service["calls"] == 0
    save(table(age_days=0.6, next_in=10))
    calc.convert(1, "USD", "INR")
    assert service["calls"] == 1


def test_offline_uses_rates_up_to_seven_days_old_and_says_so(service):
    service["up"] = False
    save(table(age_days=3))
    out = calc.convert(1, "USD", "INR")
    assert out.startswith("1 USD = 90 INR. I couldn't reach the rate service, so that's using rates from ")


def test_offline_never_guesses(service):
    service["up"] = False
    with pytest.raises(ToolError, match="without the internet"):
        calc.convert(1, "USD", "INR")                 # nothing saved
    save(table(age_days=8))
    with pytest.raises(ToolError, match="without the internet"):
        calc.convert(1, "USD", "INR")                 # too old
    config.FX_CACHE_FILE.write_text("not json", encoding="utf-8")
    with pytest.raises(ToolError):
        calc.convert(1, "USD", "INR")


def test_unknown_currency(service):
    with pytest.raises(ToolError, match="no exchange rate for XYZ"):
        calc.convert(1, "XYZ", "INR")


def test_only_the_base_currency_is_sent(monkeypatch):
    asked = []

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"result": "success", "time_last_update_unix": 1, "time_next_update_unix": 2,
                    "rates": RATES}

    monkeypatch.setattr(requests, "get", lambda url, **kw: asked.append((url, kw)) or Response())
    calc.convert(12345, "AED", "INR")
    assert asked == [("https://open.er-api.com/v6/latest/USD", {"timeout": 5})]


# ---------- the date is said by DAS, not left to the model ----------
def money_ctx(lang="en-IN"):
    ctx = ToolContext(lang=lang)
    ctx.after = []
    ctx.say_after = ctx.after.append
    return ctx


def run_convert(ctx, source="AED", target="INR"):
    return Executor().run_call(
        "convert", json.dumps({"value": 100, "from_unit": source, "to_unit": target}), ctx)


def test_the_rate_date_is_a_line_of_its_own(service):
    save({**table(), "updated": 1764936000.0, "fetched": time.time(), "next": time.time() + 3600})
    ctx = money_ctx()
    out = run_convert(ctx)
    day = calc.datetime.fromtimestamp(1764936000.0)
    assert ctx.after == [f"That's using the exchange rate of {day.day} December."]
    assert out.startswith("100 AED = 2500 INR.") and "December" not in out and "do not mention" in out


def test_the_rate_date_in_malayalam_and_offline(service):
    service["up"] = False
    save(table(age_days=3))
    ctx = money_ctx("ml-IN")
    run_convert(ctx)
    assert len(ctx.after) == 1 and ctx.after[0].startswith("നിരക്ക് സേവനം കിട്ടിയില്ല")
    ctx = money_ctx()
    run_convert(ctx)
    assert ctx.after[0].startswith("I couldn't reach the rate service, so that's using rates from ")


def test_units_have_no_date(service):
    ctx = money_ctx()
    run_convert(ctx, "km", "miles")
    assert ctx.after == []


def test_asking_for_a_rate_again_calls_the_tool_again():
    history = [{"role": "user", "content": "100 dirhams in rupees."},
               {"role": "assistant", "content": "100 dirhams is about 2,534.71 rupees."},
               {"role": "user", "content": "100 dirhams in rupees."}]
    assert without_old_answers(history) == history[-1:]
    for text in ("100 dirhams in rupees.", "How many rupees is 100 dirhams?", "What's the exchange rate?",
                 "100 ദിർഹം എത്ര രൂപയാണ്?"):
        assert "call convert before answering" in lookup_note(text), text
    for text in ("Remind me to give 500 rupees to Amma", "Convert that to rupees",
                 "Add 'pay 200 dollars' to my to-dos", "How many cents is 2 acres?"):
        assert "convert" not in lookup_note(text), text


@pytest.mark.parametrize("route", ["small", "big"])
def test_convert_says_that_cent_is_land_and_needs_no_web_search(route):
    described = {s["function"]["name"]: s["function"]["description"] for s in Executor().schemas(route)}
    text = described["convert"]
    assert "never by web search" in text and "land in cent and acre" in text
    assert "1/100" not in text          # given the factor, the model worked the sum out itself


# ---------- through the executor ----------
def test_the_tools_never_ask():
    asked = []
    ctx = ToolContext()
    ctx.untrusted = ctx.private = True
    ctx.ask_approval = lambda *a: asked.append(a) or False
    out = Executor().run_call("calculate", json.dumps({"expression": "6*7"}), ctx)
    assert out == "6*7 = 42" and not asked
    assert Executor().run_call("calculate", json.dumps({"expression": "os"}), ctx).startswith("Error")
