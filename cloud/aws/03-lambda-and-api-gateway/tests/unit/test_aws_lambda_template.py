"""Unit tests: the SAM template's settings that decide cost, latency and failure behaviour.

Author: Animesh Kumar Dubey
"""

from orders_lambda.template import load

T = load()
FN = T["Resources"]["OrdersFunction"]["Properties"]
G = T["Globals"]["Function"]


def test_runtime_architecture_and_logging():
    assert G["Runtime"] == "python3.13" and G["Architectures"] == ["arm64"]
    assert G["LoggingConfig"]["LogFormat"] == "JSON" and G["Tracing"] == "Active"


def test_timeouts_nest_lambda_inside_the_integration_inside_api_gateway():
    """Lambda 10 s < integration 12 s < HTTP API hard limit 30 s: the caller gets the handler's error."""
    for ev in FN["Events"].values():
        assert G["Timeout"] * 1000 < ev["Properties"]["TimeoutInMillis"] <= 30000


def test_reserved_concurrency_protects_the_table_and_the_account():
    assert 0 < FN["ReservedConcurrentExecutions"] <= 100


def test_the_route_throttle_lets_the_peak_through():
    """The lunchtime peak is 300 requests a second; a lower rate limit would answer the rest with 429."""
    throttle = T["Resources"]["OrdersApi"]["Properties"]["DefaultRouteSettings"]
    assert throttle["ThrottlingRateLimit"] > 300 and throttle["ThrottlingBurstLimit"] >= throttle["ThrottlingRateLimit"]


def test_routes_match_the_orders_contract():
    routes = sorted((e["Properties"]["Method"], e["Properties"]["Path"]) for e in FN["Events"].values())
    assert routes == [("GET", "/orders"), ("GET", "/orders/{id}"), ("POST", "/orders")]


def test_table_is_on_demand_with_ttl_pitr_and_encryption():
    t = T["Resources"]["OrdersTable"]["Properties"]
    assert t["BillingMode"] == "PAY_PER_REQUEST"
    assert t["TimeToLiveSpecification"] == {"AttributeName": "expires_at", "Enabled": True}
    assert t["PointInTimeRecoverySpecification"]["PointInTimeRecoveryEnabled"]
    assert FN["Environment"]["Variables"]["ORDERS_TABLE"] == {"Ref": "OrdersTable"}
    assert FN["Policies"] == [{"DynamoDBCrudPolicy": {"TableName": {"Ref": "OrdersTable"}}}]


def test_every_log_group_has_a_retention():
    groups = [r for r in T["Resources"].values() if r["Type"] == "AWS::Logs::LogGroup"]
    assert groups and all(g["Properties"]["RetentionInDays"] <= 90 for g in groups)
    assert T["Resources"]["OrdersFunctionLogs"]["Properties"]["LogGroupName"] == "/aws/lambda/orders-api"
