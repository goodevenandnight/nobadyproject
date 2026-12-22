from httpx import AsyncClient


async def test_tools_require_login(client: AsyncClient) -> None:
    response = await client.get("/api/v1/tools")
    assert response.status_code == 401


async def test_tools_list_exposes_manifest_schema(authed_client: AsyncClient) -> None:
    response = await authed_client.get("/api/v1/tools")
    assert response.status_code == 200
    tools = {tool["name"]: tool for tool in response.json()}
    assert "hash" in tools
    hash_tool = tools["hash"]
    assert hash_tool["category"] == "toolbox"
    assert hash_tool["params"]["properties"]["algorithms"]["default"] == "all"
    assert hash_tool["inputs"][0]["name"] == "src"
    assert hash_tool["network"] == "none"


async def test_tools_filter_invalid_category(authed_client: AsyncClient) -> None:
    response = await authed_client.get("/api/v1/tools", params={"category": "unknown"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
