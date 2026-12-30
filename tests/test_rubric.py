from app.rubric import WEIGHTS, evaluate

EVIDENCE = [{"id": "E1", "url": "https://x.com", "kind": "website",
             "text": "We hold 40 million private patient records"}]
QUOTE = {"id": "E1", "quote": "40 million private patient records"}


def answer(partner=3, buyer=3, licensability=None, quote=QUOTE):
    scores = {"data_partner": partner, "buyer": buyer}
    result = {
        side: {n: {"citations": [quote] if scores[side] else [], "reason": "r",
                   "score": scores[side]} for n in names}
        for side, names in WEIGHTS.items()
    }
    if licensability is not None:
        result["data_partner"]["licensability"]["score"] = licensability
    return result


def test_low_licensability_caps_only_the_data_partner_side():
    for score in (0, 1):
        r = evaluate(answer(licensability=score), EVIDENCE, True)
        assert r["sides"]["data_partner"]["level"] == "partial_fit"
        assert (r["verdict"], r["best_side"], r["route"]) == ("strong_fit", "buyer", "both")
        assert "capped" in r["cap_reason"]


def test_capped_partner_that_is_not_a_buyer_is_only_partial():
    r = evaluate(answer(buyer=0, licensability=1), EVIDENCE, True)
    assert (r["verdict"], r["route"]) == ("partial_fit", "data_partner")


def test_good_licensability_is_not_capped():
    r = evaluate(answer(licensability=2), EVIDENCE, True)
    assert r["sides"]["data_partner"]["level"] == "strong_fit" and r["cap_reason"] is None


def test_invented_quotes_earn_nothing():
    r = evaluate(answer(quote={"id": "E1", "quote": "we own billions of rows"}), EVIDENCE, True)
    assert r["score"] == 0 and len(r["rejected_citations"]) == 10


def test_a_real_quote_with_the_wrong_id_is_credited_to_its_true_source():
    r = evaluate(answer(quote={**QUOTE, "id": "E9"}), EVIDENCE, True)
    cite = r["sides"]["buyer"]["criteria"]["builds_ai"]["citations"][0]
    assert (cite["id"], cite["url"]) == ("E1", "https://x.com") and not r["rejected_citations"]


def test_silence_only_counts_as_not_fit_when_the_site_was_read():
    assert evaluate(answer(0, 0), EVIDENCE, True)["verdict"] == "not_fit"
    assert evaluate(answer(0, 0), EVIDENCE, False)["verdict"] == "insufficient_evidence"
