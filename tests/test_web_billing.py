from web_helpers import call, create, client


def test_billing_scope(tmp_path):
    c = client(tmp_path)
    tid = create(c)
    assert call(c, "billingCall", tid, "collection-state").json()["details"] == []
    assert call(c, "billingCall", tid, "detail-add", {"path": ["/"]}).status_code == 404
    assert call(c, "billingAdd", tid, "receipt", ["../../input.csv"]).status_code == 404
    assert call(c, "billingAdd", tid, "bogus", []).status_code == 422
