from livefolio_preview.lambda_handler import handler


def test_gateway_v2_event_reaches_fastapi_with_dev_stage_prefix():
    response = handler({
        "version": "2.0", "routeKey": "GET /health", "rawPath": "/dev/health",
        "rawQueryString": "", "headers": {"host": "example.execute-api.us-east-1.amazonaws.com"},
        "requestContext": {"stage": "dev", "http": {
            "method": "GET", "path": "/dev/health", "sourceIp": "127.0.0.1",
            "protocol": "HTTP/1.1", "userAgent": "test"
        }}, "isBase64Encoded": False
    }, None)
    assert response["statusCode"] == 200
    assert response["body"] == '{"status":"ok"}'
