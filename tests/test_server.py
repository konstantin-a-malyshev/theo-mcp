import anyio
import datetime
import json
import os
import sys
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

_SRC = os.path.join(os.path.dirname(__file__), "..", "src")
sys.path.insert(0, _SRC)

from theo_mcp_server.cloud_storage import OwnCloudStorage
from theo_mcp_server.config import get_config

_env = os.environ.copy()
_env["PYTHONPATH"] = _SRC

server_params = StdioServerParameters(
    command=os.path.join(".venv", "Scripts", "python.exe"),
    args=["-m", "theo_mcp_server"],
    env=_env,
)

@pytest.fixture
async def mcp_session():
    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            yield session

@pytest.fixture
def cloud_storage():
    return OwnCloudStorage.from_config(get_config())

@pytest.mark.anyio
async def test_get_verse_by_caption(mcp_session):
    result = await mcp_session.call_tool("get_verse_by_caption", {"caption": "Jn 9:22"})
    dict = result.structuredContent

    # print(json.dumps(dict, indent=2, ensure_ascii=False))

    assert dict.get('caption') == "Jn 9:22"

@pytest.mark.anyio
async def test_get_notion_by_id(mcp_session):
    result = await mcp_session.call_tool("get_notion_by_id", {"id": 122884320})
    dict = result.structuredContent
    print(json.dumps(dict, indent=2, ensure_ascii=False))
    assert dict.get('internal_id') == 122884320


@pytest.mark.anyio
async def test_get_notion_by_caption(mcp_session):
    result = await mcp_session.call_tool("get_notion_by_caption", {"caption": "Тема \"Час Иисуса\""})
    dict = result.structuredContent
    print(json.dumps(dict, indent=2, ensure_ascii=False))
    assert dict.get('caption') == "Тема \"Час Иисуса\""

@pytest.mark.anyio
async def test_create_notion(mcp_session):
    prefix = "test_create_notion"
    timestamp = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")

    to_caption = f"{prefix}_TO_{timestamp}"
    from_caption = f"{prefix}_FROM_{timestamp}"
    test_caption = f"{prefix}_TEST_{timestamp}"

    to_result   = await mcp_session.call_tool("create_notion", {"caption": to_caption})
    from_result = await mcp_session.call_tool("create_notion", {"caption": from_caption})
    test_result = await mcp_session.call_tool("create_notion", {"caption": test_caption, "relationships": {"isSupportedBy": [to_caption], "supports": [from_caption]}})

    to_caption =  to_result.structuredContent["created"]["caption"]
    from_caption = from_result.structuredContent["created"]["caption"]
    test_caption = test_result.structuredContent["created"]["caption"]

    test_id = test_result.structuredContent["created"]["internal_id"]

    test_vertex = await mcp_session.call_tool("get_notion_by_id", {"id": test_id})

    assert test_vertex.structuredContent["caption"] == test_caption
    assert any(edge for edge in test_vertex.structuredContent["relationships"]['isSupportedBy'] if edge["caption"] == to_caption)
    assert any(edge for edge in test_vertex.structuredContent["relationships"]['supports']      if edge["caption"] == from_caption)

    # print(json.dumps(test_vertex.structuredContent, indent=2, ensure_ascii=False))

    result = await mcp_session.call_tool("delete_notion_by_caption", {"caption": to_caption})
    assert result.structuredContent["deleted"] is True
    result = await mcp_session.call_tool("delete_notion_by_caption", {"caption": from_caption})
    assert result.structuredContent["deleted"] is True
    result = await mcp_session.call_tool("delete_notion_by_caption", {"caption": test_caption})
    assert result.structuredContent["deleted"] is True

@pytest.mark.anyio
async def test_notion_description(mcp_session):
    timestamp = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")
    caption = f"test_notion_description_{timestamp}"
    try:
        created = await mcp_session.call_tool("create_notion", {"caption": caption, "description": "first"})
        assert not created.isError
        notion = await mcp_session.call_tool("get_notion_by_caption", {"caption": caption})
        assert notion.structuredContent["description"] == "first"

        updated = await mcp_session.call_tool("update_notion", {"caption": caption, "properties": {"description": "second"}})
        assert updated.structuredContent["description"] == "second"

        renamed = await mcp_session.call_tool("update_notion", {"caption": caption, "properties": {"caption": "x"}})
        assert renamed.isError
        unknown = await mcp_session.call_tool("update_notion", {"caption": caption, "properties": {"bogus": "x"}})
        assert unknown.isError
    finally:
        deleted = await mcp_session.call_tool("delete_notion_by_caption", {"caption": caption})
        assert deleted.structuredContent["deleted"] is True

@pytest.mark.anyio
async def test_get_notion_group_by_caption(mcp_session):
    result = await mcp_session.call_tool("get_notion_group_by_caption", {"caption": "John"})
    dict = result.structuredContent
    print(json.dumps(dict, indent=2, ensure_ascii=False))
    assert dict.get('caption') == "John"

@pytest.mark.anyio
async def test_create_relationship(mcp_session):
    prefix = "test_create_relationship"
    timestamp = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")

    from_caption = f"{prefix}_FROM_{timestamp}"
    to_caption = f"{prefix}_TO_{timestamp}"

    from_result = await mcp_session.call_tool("create_notion", {"caption": from_caption})
    to_result   = await mcp_session.call_tool("create_notion", {"caption": to_caption})

    result = await mcp_session.call_tool("create_relationship", {
        "relationship": "refersTo",
        "sourceCaption": from_caption,
        "targetCaption": to_caption
    })

    from_vertex = await mcp_session.call_tool("get_notion_by_caption", {"caption": from_caption})
    from_vertex = from_vertex.structuredContent

    print(json.dumps(from_vertex, indent=2, ensure_ascii=False))

    assert any(edge for edge in from_vertex["relationships"]['refersTo'] if edge["caption"] == to_caption)

    result = await mcp_session.call_tool("delete_notion_by_caption", {"caption": from_caption})
    assert result.structuredContent["deleted"] is True
    result = await mcp_session.call_tool("delete_notion_by_caption", {"caption": to_caption})
    assert result.structuredContent["deleted"] is True

@pytest.mark.anyio
async def test_create_relationships(mcp_session):
    prefix = "test_create_relationships"
    timestamp = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")

    from_caption = f"{prefix}_FROM_{timestamp}"
    to_caption = f"{prefix}_TO_{timestamp}"

    from_result = await mcp_session.call_tool("create_notion", {"caption": from_caption})
    to_result   = await mcp_session.call_tool("create_notion", {"caption": to_caption})

    result = await mcp_session.call_tool("create_relationships", {
        "relationships": [{
        "relationship": "refersTo",
        "sourceCaption": from_caption,
        "targetCaption": to_caption
    }]})
    from_vertex = await mcp_session.call_tool("get_notion_by_caption", {"caption": from_caption})
    from_vertex = from_vertex.structuredContent

    print(json.dumps(from_vertex, indent=2, ensure_ascii=False))

    assert any(edge for edge in from_vertex["relationships"]['refersTo'] if edge["caption"] == to_caption)

    result = await mcp_session.call_tool("delete_notion_by_caption", {"caption": from_caption})
    assert result.structuredContent["deleted"] is True
    result = await mcp_session.call_tool("delete_notion_by_caption", {"caption": to_caption})
    assert result.structuredContent["deleted"] is True

@pytest.mark.anyio
async def test_delete_relationship(mcp_session):
    prefix = "test_delete_relationship"
    timestamp = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")

    from_caption = f"{prefix}_FROM_{timestamp}"
    to_caption = f"{prefix}_TO_{timestamp}"

    await mcp_session.call_tool("create_notion", {"caption": from_caption})
    await mcp_session.call_tool("create_notion", {"caption": to_caption})

    await mcp_session.call_tool(
        "create_relationship",
        {
            "relationship": "refersTo",
            "sourceCaption": from_caption,
            "targetCaption": to_caption,
        },
    )

    delete_result = await mcp_session.call_tool(
        "delete_relationship",
        {
            "relationship": "refersTo",
            "sourceCaption": from_caption,
            "targetCaption": to_caption,
        },
    )
    delete_payload = delete_result.structuredContent
    assert delete_payload["deleted_edges"] >= 1

    from_vertex = await mcp_session.call_tool("get_notion_by_caption", {"caption": from_caption})
    from_vertex = from_vertex.structuredContent

    assert not any(edge for edge in from_vertex.get("relationships", {}).get("refersTo", []) if edge["caption"] == to_caption)

    result = await mcp_session.call_tool("delete_notion_by_caption", {"caption": from_caption})
    assert result.structuredContent["deleted"] is True
    result = await mcp_session.call_tool("delete_notion_by_caption", {"caption": to_caption})
    assert result.structuredContent["deleted"] is True

@pytest.mark.anyio
async def test_list_notion_groups_and_notions(mcp_session):
    prefix = "test_list_notion_groups_and_notions"
    timestamp = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")

    notion_group_caption = f"{prefix}_GROUP_{timestamp}"
    notion_caption       = f"{prefix}_NOTION_{timestamp}"

    group_result = await mcp_session.call_tool("create_notion_group", {"caption": notion_group_caption})
    notion_result = await mcp_session.call_tool("create_notion", {"caption": notion_caption})

    search_result = await mcp_session.call_tool("list_notion_groups_and_notions", {
        "searchText": timestamp,
        "limit": 10
    })

    dicts = search_result.structuredContent

    print(json.dumps(dicts, indent=2, ensure_ascii=False))

    found = dicts.get("result")

    print(json.dumps(found, indent=2, ensure_ascii=False))


    assert any(d for d in found if d["caption"] == notion_group_caption or d["caption"] == notion_caption)

    result = await mcp_session.call_tool("delete_notion_by_caption", {"caption": notion_caption})
    assert result.structuredContent["deleted"] is True
    result = await mcp_session.call_tool("delete_notion_group_by_caption", {"caption": notion_group_caption})
    assert result.structuredContent["deleted"] is True

@pytest.mark.anyio
async def test_get_verses_by_captions(mcp_session):
    captions = ["Jn 1:1", "Jn 1:2", "Jn 1:3"]
    result = await mcp_session.call_tool("get_verses_by_captions", {"captions": captions})
    dicts = result.structuredContent.get("result")

    print(json.dumps(dicts, indent=2, ensure_ascii=False))

    assert len(dicts) == 3

@pytest.mark.anyio
async def test_list_quotations_by_status(mcp_session):
    result = await mcp_session.call_tool("list_quotations_by_status", {"status": "new", "limit": 5})
    dicts = result.structuredContent.get("result")

    print(json.dumps(dicts, indent=2, ensure_ascii=False))

    assert len(dicts) >= 0

@pytest.mark.anyio
async def test_quotation_lifecycle(mcp_session):
    prefix = "test_quotation_lifecycle"
    timestamp = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")

    caption = f"{prefix}_{timestamp}"
    text = f"Quotation text {timestamp}"
    book = "Test Book"
    position = "p. 1"

    create_result = await mcp_session.call_tool(
        "create_quotation",
        {
            "caption": caption,
            "text": text,
            "book": book,
            "position": position,
        },
    )
    created = create_result.structuredContent["created"]

    assert created["caption"] == caption
    assert created["text"] == text
    assert created["book"] == book
    assert created["position"] == position
    assert created["status"] == "new"

    get_result = await mcp_session.call_tool("get_quotation_by_caption", {"caption": caption})
    quotation = get_result.structuredContent

    assert quotation["caption"] == caption
    assert quotation["text"] == text
    assert quotation["book"] == book
    assert quotation["position"] == position
    assert quotation["status"] == "new"

    new_text = f"Updated quotation text {timestamp}"
    update_text_result = await mcp_session.call_tool(
        "update_quotation",
        {"caption": caption, "text": new_text},
    )
    text_updated_quotation = update_text_result.structuredContent

    assert text_updated_quotation["caption"] == caption
    assert text_updated_quotation["text"] == new_text
    # untouched fields keep their values
    assert text_updated_quotation["book"] == book
    assert text_updated_quotation["position"] == position
    assert text_updated_quotation["status"] == "new"

    new_book = f"Updated Book {timestamp}"
    new_position = "p. 2"
    update_many_result = await mcp_session.call_tool(
        "update_quotation",
        {
            "caption": caption,
            "book": new_book,
            "position": new_position,
            "status": "suspended",
        },
    )
    many_updated_quotation = update_many_result.structuredContent

    assert many_updated_quotation["text"] == new_text
    assert many_updated_quotation["book"] == new_book
    assert many_updated_quotation["position"] == new_position
    assert many_updated_quotation["status"] == "suspended"

    get_updated_fields_result = await mcp_session.call_tool("get_quotation_by_caption", {"caption": caption})
    reread_quotation = get_updated_fields_result.structuredContent

    assert reread_quotation["text"] == new_text
    assert reread_quotation["book"] == new_book
    assert reread_quotation["position"] == new_position

    empty_update_result = await mcp_session.call_tool("update_quotation", {"caption": caption})
    assert empty_update_result.isError

    invalid_status_result = await mcp_session.call_tool(
        "update_quotation",
        {"caption": caption, "status": "bogus"},
    )
    assert invalid_status_result.isError

    set_status_result = await mcp_session.call_tool(
        "set_quotation_status",
        {"caption": caption, "status": "processed"},
    )
    updated = set_status_result.structuredContent

    assert updated["caption"] == caption
    assert updated["status"] == "processed"

    get_updated_result = await mcp_session.call_tool("get_quotation_by_caption", {"caption": caption})
    updated_quotation = get_updated_result.structuredContent

    assert updated_quotation["caption"] == caption
    assert updated_quotation["status"] == "processed"

    list_result = await mcp_session.call_tool(
        "list_quotations_by_status",
        {"status": "processed", "limit": 50},
    )
    quotations = list_result.structuredContent.get("result")

    assert isinstance(quotations, list)
    assert len(quotations) >= 0

    delete_result = await mcp_session.call_tool("delete_quotation_by_caption", {"caption": caption})
    assert delete_result.structuredContent["deleted"] is True

@pytest.mark.anyio
async def test_get_verse_group_by_caption(mcp_session):
    result = await mcp_session.call_tool("get_verse_group_by_caption", {"caption": "Jn 11:51-53"})
    dict = result.structuredContent
    print(json.dumps(dict, indent=2, ensure_ascii=False))
    assert dict.get('caption') == "Jn 11:51-53"

@pytest.mark.anyio
async def test_create_verse_group(mcp_session):
    prefix = "test_create_verse_group Jn 1:1-2 "
    timestamp = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")

    caption = f"{prefix}_{timestamp}"

    result = await mcp_session.call_tool("create_verse_group", {"caption": caption, "verses": ["Jn 1:1", "Jn 1:2"]})
    created_caption = result.structuredContent["created"]["caption"]

    print(json.dumps(result.structuredContent, indent=2, ensure_ascii=False))

    assert created_caption == caption

    result = await mcp_session.call_tool("delete_verse_group_by_caption", {"caption": caption})
    assert result.structuredContent["deleted"] is True

@pytest.mark.anyio
async def test_get_notion_groups_tree(mcp_session):
    result = await mcp_session.call_tool("get_notion_groups_tree")
    print(json.dumps(result.structuredContent, indent=2, ensure_ascii=False))
    dicts = result.structuredContent
    assert len(dicts) > 0

    result = await mcp_session.call_tool("get_notions_tree")
    print(json.dumps(result.structuredContent, indent=2, ensure_ascii=False))
    dicts = result.structuredContent
    assert len(dicts) > 0

@pytest.mark.anyio
async def test_create_diagram_by_captions(mcp_session, cloud_storage):
    prefix = "test_create_diagram_by_captions"
    timestamp = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")
    a_caption = f"{prefix}_A_{timestamp}"
    b_caption = f"{prefix}_B_{timestamp}"

    await mcp_session.call_tool("create_notion", {"caption": a_caption})
    await mcp_session.call_tool(
        "create_notion",
        {"caption": b_caption, "relationships": {"isSupportedBy": [a_caption]}},
    )

    try:
        result = await mcp_session.call_tool(
            "create_diagram_by_captions",
            {"captions": [a_caption, b_caption]},
        )
        data = result.structuredContent
        filename = data.get("filename")
        download_url = data.get("download_url")
        assert isinstance(filename, str) and filename.endswith(".svg")
        assert isinstance(download_url, str) and download_url.startswith("http")

        # Clean up the uploaded file from the cloud after a successful check.
        cloud_storage.delete(filename)
    finally:
        await mcp_session.call_tool("delete_notion_by_caption", {"caption": b_caption})
        await mcp_session.call_tool("delete_notion_by_caption", {"caption": a_caption})


@pytest.mark.anyio
async def test_create_scholarly_work(mcp_session):
    prefix = "test_create_scholarly_work"
    timestamp = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")

    caption = f"{prefix}_{timestamp}"

    result = await mcp_session.call_tool("create_scholarly_work", {"caption": caption})
    created = result.structuredContent["created"]

    print(json.dumps(result.structuredContent, indent=2, ensure_ascii=False))

    assert created["caption"] == caption
    assert created["label"] == "scholarlyWork"

    get_result = await mcp_session.call_tool("get_scholarly_work_by_caption", {"caption": caption})
    assert get_result.structuredContent.get("caption") == caption

    delete_result = await mcp_session.call_tool("delete_scholarly_work_by_caption", {"caption": caption})
    assert delete_result.structuredContent["deleted"] is True


@pytest.mark.anyio
async def test_reception_work_and_passage(mcp_session):
    prefix = "test_reception"
    timestamp = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")

    work_caption = f"{prefix}_WORK_{timestamp}"
    passage_caption = f"{prefix}_PASSAGE_{timestamp}"
    verse_caption = "Jn 8:21"

    work_result = await mcp_session.call_tool(
        "create_reception_work",
        {
            "caption": work_caption,
            "properties": {
                "titleLatin": "Apologia",
                "tlgAuthorId": "tlg0645",
                "corpusPath": "tlg0645_JUSTINUS_MARTYR/tlg0645.001_Apologia/tlg0645.001_Apologia.xml",
                "ctsUrn": "urn:cts:greekLit:tlg0645.tlg001",
                "language": "grc",
                "fragmentary": "False",
                "dateNotBefore": "150",
                "corpusLocator": {"locus": {"levels": {"chapter": "chapter", "paragraph": "section"}}},
            },
        },
    )
    created_work = work_result.structuredContent["created"]
    assert created_work["label"] == "receptionWork"
    assert created_work["tlgAuthorId"] == "tlg0645"
    assert created_work["fragmentary"] is False
    assert created_work["dateNotBefore"] == 150
    locator = '{"locus":{"levels":{"chapter":"chapter","paragraph":"section"}}}'
    assert created_work["corpusLocator"] == locator

    passage_result = await mcp_session.call_tool(
        "create_reception_passage",
        {
            "caption": passage_caption,
            "properties": {
                "reference": verse_caption,
                "referenceSystem": "NTG",
                "referenceType": "quotation",
                "edition": "Goodspeed",
                "locusStart": "2.1",
                "locusLevels": "chapter.paragraph",
                "pageStart": "26",
                "lineStart": "1",
                "ctsUrn": "urn:cts:greekLit:tlg0645.tlg001:2.1.1",
                "ctsUrnStatus": "exact",
                "sourceKey": f"test:{timestamp}",
            },
            "relationships": {
                "isContainedIn": [work_caption],
                "refersTo": [verse_caption],
            },
        },
    )
    created_passage = passage_result.structuredContent["created"]
    assert created_passage["label"] == "receptionPassage"
    assert created_passage["pageStart"] == 26
    assert created_passage["locusLevels"] == "chapter.paragraph"

    get_result = await mcp_session.call_tool(
        "get_reception_passage_by_caption", {"caption": passage_caption}
    )
    passage = get_result.structuredContent
    print(json.dumps(passage, indent=2, ensure_ascii=False))

    assert passage["caption"] == passage_caption
    assert any(
        edge["caption"] == verse_caption for edge in passage["relationships"]["refersTo"]
    )
    # the containing work is summarised alongside the passage
    assert passage["receptionWork"]["caption"] == work_caption
    assert passage["receptionWork"]["tlgAuthorId"] == "tlg0645"
    assert passage["receptionWork"]["ctsUrn"] == "urn:cts:greekLit:tlg0645.tlg001"
    assert passage["receptionWork"]["corpusPath"].endswith("tlg0645.001_Apologia.xml")
    assert passage["receptionWork"]["corpusLocator"] == locator

    updated = await mcp_session.call_tool(
        "update_reception_passage",
        {"caption": passage_caption, "properties": {"textRu": "Я отхожу", "certainty": "uncertain"}},
    )
    assert updated.structuredContent["textRu"] == "Я отхожу"
    assert updated.structuredContent["certainty"] == "uncertain"

    search_result = await mcp_session.call_tool(
        "list_reception_works_and_passages", {"searchText": f"{prefix}_", "limit": 10}
    )
    found = {row["caption"] for row in search_result.structuredContent["result"]}
    assert {work_caption, passage_caption} <= found

    for tool, caption in (
        ("delete_reception_passage_by_caption", passage_caption),
        ("delete_reception_work_by_caption", work_caption),
    ):
        delete_result = await mcp_session.call_tool(tool, {"caption": caption})
        assert delete_result.structuredContent["deleted"] is True


@pytest.mark.anyio
async def test_reception_passage_analysis_lifecycle(mcp_session):
    timestamp = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")
    passage_caption = f"test_analysis_PASSAGE_{timestamp}"
    analyst = "ai:claude-code; model=claude-opus-5-5; skill=refine-reception-classification@test"
    await mcp_session.call_tool("create_reception_passage", {"caption": passage_caption})

    caption = None
    try:
        created = await mcp_session.call_tool(
            "create_reception_passage_analysis",
            {
                "passageCaption": passage_caption,
                "analyst": analyst,
                "classificationVersion": "0.4",
                "classification": {
                    "R.wording": "recast",
                    "R.function": ["naming", "proof"],
                    "C.purpose": ["exegesis", "polemic"],
                    "C.worship-type": "n/a",
                    "C.argument": "!no-fit",
                    "C.stance": "!undecided[assertive, hedged]",
                    "C.not-in-any-version": "brand-new-value",
                },
                "properties": {
                    "textBefore": "τὰ πρὸ τοῦ",
                    "textPassage": "«φάγωμεν αὐτοῦ τῆς σαρκός» (Jn 6:53)",
                    "textAfter": "τὰ μετὰ ταῦτα",
                    "translationEn": "What precedes. ▶ \"Let us eat of his flesh\" (Jn 6:53) ◀ What follows.",
                    "translationRu": "Что прежде. ▶ «Будем есть плоть Его» (Ин 6:53) ◀ Что после.",
                    "tokensInput": 12,
                    "tokensCacheWrite5m": 0,
                    "tokensCacheWrite1h": 3456,
                    "tokensCacheRead": 98765,
                    "tokensOutput": 2345,
                    "durationSeconds": 1.1,
                    "costUsd": 1.4361,
                    "referencePurpose": "назвать Христа истинной пищей",
                    "contextPurpose": "лестница наименований Христа",
                    "contextQuestion": "как восходят к Отцу?",
                    "contextAnswer": "через ступени-наименования Сына",
                    "contextRejectedAnswer": "к Отцу можно прийти минуя Сына",
                    "referenceExegesis": "—",
                    "strainedDimensions": ["R.function"],
                    "opponents": ["gnostics: Heracleon"],
                    "evidence": "R.wording: 305.30",
                    "analystNotes": "C.argument: no value for a ladder of names",
                },
            },
        )
        assert not created.isError, created.content
        analysis = created.structuredContent
        caption = analysis["caption"]
        assert caption == f"{passage_caption} @ {analysis['createdAt']}"
        assert analysis["label"] == "receptionPassageAnalysis"
        assert "analyzedAt" not in analysis
        assert analysis["analyst"] == analyst
        assert analysis["classification"] == {
            "R.function": ["naming", "proof"],
            "R.wording": ["recast"],
            "C.argument": ["!no-fit"],
            "C.not-in-any-version": ["brand-new-value"],
            "C.purpose": ["exegesis", "polemic"],
            "C.stance": ["!undecided[assertive|hedged]"],
            "C.worship-type": ["n/a"],
        }
        assert "rWording" not in analysis
        assert analysis["failedDimensions"] == ["C.argument", "C.stance"]
        assert analysis["strainedDimensions"] == ["R.function"]
        assert analysis["contextRejectedAnswer"] == "к Отцу можно прийти минуя Сына"
        assert analysis["analystNotes"].startswith("C.argument")
        assert analysis["opponents"] == "gnostics: Heracleon"
        assert analysis["textBefore"] == "τὰ πρὸ τοῦ"
        assert analysis["textPassage"] == "«φάγωμεν αὐτοῦ τῆς σαρκός» (Jn 6:53)"
        assert analysis["textAfter"] == "τὰ μετὰ ταῦτα"
        assert "▶" in analysis["translationEn"]
        assert "▶" in analysis["translationRu"]
        assert analysis["referenceExegesis"] == "—"
        assert analysis["tokensInput"] == 12
        assert analysis["tokensCacheWrite5m"] == 0
        assert analysis["tokensCacheWrite1h"] == 3456
        assert analysis["tokensCacheRead"] == 98765
        assert analysis["tokensOutput"] == 2345
        assert analysis["durationSeconds"] == 1.1
        assert analysis["costUsd"] == 1.4361
        assert analysis["receptionPassage"]["caption"] == passage_caption

        # the passage shows the analysis as an incoming edge
        passage = (await mcp_session.call_tool(
            "get_reception_passage_by_caption", {"caption": passage_caption}
        )).structuredContent
        assert [e["caption"] for e in passage["relationships"]["isAnalyzedBy"]] == [caption]

        bad = await mcp_session.call_tool(
            "create_reception_passage_analysis",
            {
                "passageCaption": passage_caption,
                "analyst": analyst,
                "classificationVersion": "0.4",
                "classification": {"R.wording": "Word For Word"},
            },
        )
        assert bad.isError

        updated = (await mcp_session.call_tool(
            "update_reception_passage_analysis",
            {
                "caption": caption,
                "classification": {"R.wording": "verbatim", "C.worship-type": None, "C.argument": "exposition"},
                "properties": {"strainedDimensions": None, "contextPurpose": "checked"},
            },
        )).structuredContent
        assert updated["caption"] == caption
        assert updated["classification"]["R.wording"] == ["verbatim"]
        assert "C.worship-type" not in updated["classification"]
        assert updated["strainedDimensions"] == []
        assert updated["failedDimensions"] == ["C.stance"]
        assert updated["contextPurpose"] == "checked"
        assert updated["reviewStatus"] == "unreviewed"

        for bad_props in ({"reviewStatus": "maybe"}, {"reviewStatus": "rejected"}):
            bad_review = await mcp_session.call_tool(
                "update_reception_passage_analysis", {"caption": caption, "properties": bad_props}
            )
            assert bad_review.isError, bad_props
        noted = (await mcp_session.call_tool(
            "update_reception_passage_analysis",
            {"caption": caption, "properties": {"reviewNote": "to look at again"}},
        )).structuredContent
        assert noted["reviewStatus"] == "unreviewed"
        assert noted["reviewNote"] == "to look at again"
        reviewed = (await mcp_session.call_tool(
            "update_reception_passage_analysis",
            {"caption": caption,
             "properties": {"reviewStatus": "rejected", "reviewer": "Jane Doe",
                            "reviewNote": "exegesis is wrong"}},
        )).structuredContent
        assert reviewed["reviewStatus"] == "rejected"
        assert reviewed["reviewer"] == "Jane Doe"
        assert reviewed["reviewedAt"].endswith("Z")
        assert reviewed["reviewNote"] == "exegesis is wrong"
        for status, expected in (("rejected", 1), ("accepted", 0), ("unreviewed", 0)):
            found = (await mcp_session.call_tool(
                "list_reception_passage_analyses",
                {"passageCaption": passage_caption, "reviewStatus": status},
            )).structuredContent
            assert found["total"] == expected, status
        cleared = (await mcp_session.call_tool(
            "update_reception_passage_analysis",
            {"caption": caption, "properties": {"reviewStatus": None}},
        )).structuredContent
        assert cleared["reviewStatus"] == "unreviewed"
        assert cleared["reviewer"] == "Jane Doe" and cleared["reviewNote"] == "exegesis is wrong"

        listed = (await mcp_session.call_tool(
            "list_reception_passage_analyses", {"passageCaption": passage_caption}
        )).structuredContent
        assert listed["total"] == 1
        assert listed["analyses"][0]["caption"] == caption
        assert listed["analyses"][0]["receptionPassage"]["caption"] == passage_caption

        by_analyst = (await mcp_session.call_tool(
            "list_reception_passage_analyses",
            {"analyst": "skill=refine-reception-classification@test", "classificationVersion": "0.4"},
        )).structuredContent
        assert caption in {a["caption"] for a in by_analyst["analyses"]}

        for with_failures, expected in ((True, 1), (False, 0)):
            filtered = (await mcp_session.call_tool(
                "list_reception_passage_analyses",
                {"passageCaption": passage_caption, "withFailures": with_failures},
            )).structuredContent
            assert filtered["total"] == expected

        got = (await mcp_session.call_tool(
            "get_reception_passage_analysis_by_caption", {"caption": caption}
        )).structuredContent
        assert got["classification"]["R.function"] == ["naming", "proof"]
    finally:
        if caption:
            deleted = await mcp_session.call_tool(
                "delete_reception_passage_analysis_by_caption", {"caption": caption}
            )
            assert deleted.structuredContent["deleted"] is True
        await mcp_session.call_tool(
            "delete_reception_passage_by_caption", {"caption": passage_caption}
        )


@pytest.mark.anyio
async def test_reception_passage_analysis_run_lifecycle(mcp_session):
    timestamp = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")
    passage_caption = f"test_run_PASSAGE_{timestamp}"
    run_caption = f"test_RUN_{timestamp}"
    analyst = "ai:claude-code; model=claude-sonnet-5-5; skill=analyze-reception-passage@test"

    async def call(tool, arguments):
        result = await mcp_session.call_tool(tool, arguments)
        assert not result.isError, result.content
        return result.structuredContent

    await call("create_reception_passage", {"caption": passage_caption})
    analyses = []
    try:
        # one analysis made before the run, one made in it
        earlier = await call("create_reception_passage_analysis", {
            "passageCaption": passage_caption, "analyst": analyst,
            "classificationVersion": "0.4",
        })
        analyses.append(earlier["caption"])

        run = await call("create_reception_passage_analysis_run", {
            "caption": run_caption,
            "startedAt": "2026-12-04T15:00:00+03:00",
            "properties": {
                "runStatus": "running", "selectionCriteria": "test", "passagesSelected": 2,
            },
            "analysisCaptions": [earlier["caption"]],
        })
        assert run["label"] == "receptionPassageAnalysisRun"
        assert run["startedAt"] == "2026-12-04T12:00:00Z"
        assert run["passagesSelected"] == 2
        assert run["analysisCount"] == 1

        await anyio.sleep(1.1)  # the caption carries the second of creation
        made_in_run = await call("create_reception_passage_analysis", {
            "passageCaption": passage_caption, "analyst": analyst,
            "classificationVersion": "0.4",
            "runCaption": run_caption,
        })
        analyses.append(made_in_run["caption"])
        assert [e["caption"] for e in made_in_run["relationships"]["isContainedIn"]] == [run_caption]

        updated = await call("update_reception_passage_analysis_run", {
            "caption": run_caption,
            "properties": {
                "runStatus": "completed", "costUsd": 0.5, "durationSeconds": 60,
                "comments": "ok", "selectionCriteria": None,
            },
            "addAnalysisCaptions": [earlier["caption"]],
        })
        assert updated["runStatus"] == "completed"
        assert updated["costUsd"] == 0.5
        assert "selectionCriteria" not in updated
        assert updated["analysisCount"] == 2
        assert {a["passageCaption"] for a in updated["analyses"]} == {passage_caption}

        # an analysis belongs to one run
        refused = await mcp_session.call_tool(
            "create_reception_passage_analysis_run",
            {"caption": run_caption + " other", "analysisCaptions": [earlier["caption"]]},
        )
        assert refused.isError

        listed = await call("list_reception_passage_analyses", {"runCaption": run_caption})
        assert [a["caption"] for a in listed["analyses"]] == analyses[::-1]

        runs = await call("list_reception_passage_analysis_runs", {"limit": 1000})
        assert {r["caption"]: r["analysisCount"] for r in runs["runs"]}[run_caption] == 2

        await call("delete_reception_passage_analysis_run_by_caption", {"caption": run_caption})
        await call("get_reception_passage_analysis_by_caption", {"caption": analyses[0]})
    finally:
        await mcp_session.call_tool(
            "delete_reception_passage_analysis_run_by_caption", {"caption": run_caption}
        )
        for caption in analyses:
            await mcp_session.call_tool(
                "delete_reception_passage_analysis_by_caption", {"caption": caption}
            )
        await mcp_session.call_tool(
            "delete_reception_passage_by_caption", {"caption": passage_caption}
        )


@pytest.mark.anyio
async def test_list_analyses_by_verse_range(mcp_session):
    timestamp = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")
    # a quiet range, as in test_list_reception_passages: counts are deltas anyway
    start_verse, end_verse = "Mt 28:20", "Mk 1:1"
    group = f"test_arange_GROUP_{timestamp}"
    direct, via_group = f"test_arange_A_{timestamp}", f"test_arange_B_{timestamp}"
    analyst = "ai:claude-code; model=claude-sonnet-5-5; skill=analyze-reception-passage@test"
    rng = {"startVerseCaption": start_verse, "endVerseCaption": end_verse, "limit": 1000}

    async def call(tool, arguments):
        result = await mcp_session.call_tool(tool, arguments)
        assert not result.isError, result.content
        return result.structuredContent

    async def mine(arguments):
        listed = await call("list_reception_passage_analyses", arguments)
        return [a["caption"] for a in listed["analyses"]
                if a["receptionPassage"]["caption"] in (direct, via_group)]

    analyses = []
    try:
        await call("create_verse_group", {"caption": group, "relationships": {"contains": [end_verse]}})
        for caption, target in ((direct, start_verse), (via_group, group)):
            await call("create_reception_passage", {"caption": caption,
                                                    "relationships": {"refersTo": [target]}})
        for caption in (direct, direct, via_group):
            await anyio.sleep(1.1)  # the newest is told by the second of creation
            analyses.append((await call("create_reception_passage_analysis", {
                "passageCaption": caption, "analyst": analyst,
                "classificationVersion": "0.4"}))["caption"])
        old, new, grouped = analyses

        listed = await call("list_reception_passage_analyses", rng)
        assert listed["range"]["verseCount"] == 2
        assert await mine(rng) == [grouped, new, old]
        assert await mine({**rng, "latestOnly": True}) == [grouped, new]
        assert await mine({**rng, "includeVerseGroups": False}) == [new, old]
        assert await mine({**rng, "excludeVerseCaptions": [group]}) == [new, old]
        assert await mine({**rng, "passageCaption": via_group}) == [grouped]
        assert await mine({"startVerseCaption": start_verse, "limit": 1000}) == [new, old]

        refused = await mcp_session.call_tool(
            "list_reception_passage_analyses", {"endVerseCaption": end_verse}
        )
        assert refused.isError
    finally:
        for caption in analyses:
            await mcp_session.call_tool("delete_reception_passage_analysis_by_caption", {"caption": caption})
        for caption in (direct, via_group):
            await mcp_session.call_tool("delete_reception_passage_by_caption", {"caption": caption})
        await mcp_session.call_tool("delete_verse_group_by_caption", {"caption": group})


@pytest.mark.anyio
async def test_interpretation_build_run_lifecycle(mcp_session):
    timestamp = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")
    passage_caption = f"test_nrun_PASSAGE_{timestamp}"
    old_notion = f"test_nrun_OLD_{timestamp}"
    new_notion = f"test_nrun_NEW_{timestamp}"
    run_caption = f"test_NRUN_{timestamp}"
    analyst = "ai:claude-code; model=claude-sonnet-5-5; skill=build-notions@test; effort=low"

    async def call(tool, arguments):
        result = await mcp_session.call_tool(tool, arguments)
        assert not result.isError, result.content
        return result.structuredContent

    await call("create_reception_passage", {"caption": passage_caption})
    analysis = None
    try:
        analysis = (await call("create_reception_passage_analysis", {
            "passageCaption": passage_caption, "analyst": analyst.replace("build-notions", "x"),
            "classificationVersion": "0.4",
        }))["caption"]
        await call("create_interpretation", {"caption": old_notion})

        run = await call("create_interpretation_build_run", {
            "caption": run_caption,
            "startedAt": "2026-12-10T15:00:00+03:00",
            "properties": {"runStatus": "running", "analyst": analyst,
                           "selectionCriteria": "verse Jn 1:23", "meaningsSelected": 3},
            "interpretationCaptions": [old_notion],
        })
        assert run["label"] == "interpretationBuildRun"
        assert run["startedAt"] == "2026-12-10T12:00:00Z"
        assert run["meaningsSelected"] == 3
        assert run["interpretations"] == [old_notion] and run["analysisCount"] == 0
        mine = {"passageCaption": passage_caption, "latestOnly": True}
        assert (await call("list_reception_passage_analyses", {**mine, "withInterpretationBuildRun": False}))["total"] == 1
        assert (await call("list_reception_passage_analyses", {**mine, "withInterpretationBuildRun": True}))["total"] == 0

        await call("create_interpretation", {"caption": new_notion, "description": "d"})
        updated = await call("update_interpretation_build_run", {
            "caption": run_caption,
            "properties": {"runStatus": "completed", "meaningsPlaced": 3, "callsMade": 1,
                           "interpretationsCreated": 1, "interpretationsExtended": 1,
                           "costUsd": 0.05, "durationSeconds": 12.5, "selectionCriteria": None},
            "addInterpretationCaptions": [new_notion, old_notion],
            "addAnalysisCaptions": [analysis],
        })
        assert updated["runStatus"] == "completed"
        assert updated["costUsd"] == 0.05
        assert updated["interpretationsCreated"] == 1
        assert "selectionCriteria" not in updated
        assert updated["interpretations"] == sorted([new_notion, old_notion])
        assert updated["interpretationCount"] == 2  # a repeated edge is not added again
        assert updated["analyses"] == [analysis]
        assert (await call("list_reception_passage_analyses", {**mine, "withInterpretationBuildRun": False}))["total"] == 0
        assert (await call("list_reception_passage_analyses", {**mine, "withInterpretationBuildRun": True}))["total"] == 1

        notion = await call("get_interpretation_by_caption", {"caption": new_notion})
        assert notion["label"] == "interpretation"
        assert [e["caption"] for e in notion["relationships"]["isReferredBy"]] == [run_caption]
        read = await call("get_reception_passage_analysis_by_caption", {"caption": analysis})
        assert read["receptionPassage"]["caption"] == passage_caption

        # a notion where an analysis is expected
        refused = await mcp_session.call_tool(
            "update_interpretation_build_run", {"caption": run_caption, "addAnalysisCaptions": [new_notion]}
        )
        assert refused.isError
        twice = await mcp_session.call_tool("create_interpretation_build_run", {"caption": run_caption})
        assert twice.isError

        runs = await call("list_interpretation_build_runs", {"limit": 1000})
        mine = {r["caption"]: r for r in runs["runs"]}[run_caption]
        assert (mine["interpretationCount"], mine["analysisCount"]) == (2, 1)

        await call("delete_interpretation_build_run_by_caption", {"caption": run_caption})
        await call("get_interpretation_by_caption", {"caption": new_notion})
    finally:
        await mcp_session.call_tool("delete_interpretation_build_run_by_caption", {"caption": run_caption})
        for caption in (old_notion, new_notion):
            await mcp_session.call_tool("delete_interpretation_by_caption", {"caption": caption})
        if analysis:
            await mcp_session.call_tool(
                "delete_reception_passage_analysis_by_caption", {"caption": analysis}
            )
        await mcp_session.call_tool(
            "delete_reception_passage_by_caption", {"caption": passage_caption}
        )


@pytest.mark.anyio
async def test_interpretation_edges(mcp_session):
    timestamp = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")
    passage = f"test_interp_PASSAGE_{timestamp}"
    interp = f"Jn 1:23: test interpretation {timestamp} (AI)"
    idea = f"test_interp_IDEA_{timestamp}"

    async def call(tool, arguments):
        result = await mcp_session.call_tool(tool, arguments)
        assert not result.isError, result.content
        return result.structuredContent

    await call("create_reception_passage", {"caption": passage})
    analysis = None
    try:
        analysis = (await call("create_reception_passage_analysis", {
            "passageCaption": passage, "analyst": "human:test",
            "classificationVersion": "0.4",
        }))["caption"]
        await call("create_interpretation", {
            "caption": interp, "description": "Claim: x",
            "relationships": {"refersTo": ["Jn 1:23", analysis]},
        })
        await call("update_interpretation", {"caption": interp, "properties": {"description": "Claim: y"}})
        await call("create_notion", {"caption": idea, "relationships": {"isSupportedBy": [interp]}})
        read = await call("get_interpretation_by_caption", {"caption": interp})
        assert read["label"] == "interpretation" and read["description"] == "Claim: y"
        assert sorted(e["caption"] for e in read["relationships"]["refersTo"]) == sorted(["Jn 1:23", analysis])
        assert [e["caption"] for e in read["relationships"]["supports"]] == [idea]
        found = await mcp_session.call_tool("list_interpretations", {"searchText": f"test interpretation {timestamp}"})
        assert [v["caption"] for v in found.structuredContent["result"]] == [interp]
        assert (await mcp_session.call_tool("get_notion_by_caption", {"caption": interp})).isError
    finally:
        await mcp_session.call_tool("delete_notion_by_caption", {"caption": idea})
        await mcp_session.call_tool("delete_interpretation_by_caption", {"caption": interp})
        if analysis:
            await mcp_session.call_tool("delete_reception_passage_analysis_by_caption", {"caption": analysis})
        await mcp_session.call_tool("delete_reception_passage_by_caption", {"caption": passage})


@pytest.mark.anyio
async def test_reception_passage_failed_on(mcp_session):
    timestamp = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")
    work = f"test_failed_on_WORK_{timestamp}"
    passage = f"test_failed_on_PASSAGE_{timestamp}"
    run = f"test_failed_on_RUN_{timestamp}"
    analyst = "ai:claude-code; model=claude-sonnet-5-5; skill=analyze-reception-passage@test"

    async def call(tool, arguments):
        result = await mcp_session.call_tool(tool, arguments)
        assert not result.isError, result.content
        return result.structuredContent

    async def listed(**filters):
        page = await call("list_reception_passages", {"receptionWorkCaption": work, **filters})
        return [p["caption"] for p in page["passages"]]

    try:
        await call("create_reception_work", {"caption": work})
        await call("create_reception_passage", {"caption": passage})
        await call("create_relationship", {
            "relationship": "contains", "sourceCaption": work, "targetCaption": passage,
        })
        await call("create_reception_passage_analysis_run", {
            "caption": run,
            "properties": {"analyst": analyst, "classificationVersion": "0.4"},
        })
        item = {"passageCaption": passage, "failureKind": "no-analysis", "failureReason": "first"}

        # nothing is written if an item is wrong
        wrong = await mcp_session.call_tool("update_reception_passage_analysis_run", {
            "caption": run, "addFailedPassages": [item, {**item, "failureKind": "other"}],
        })
        assert wrong.isError

        await call("update_reception_passage_analysis_run",
                   {"caption": run, "addFailedPassages": [item]})
        again = {**item, "failureKind": "rejected", "failureReason": "second"}
        updated = await call("update_reception_passage_analysis_run",
                             {"caption": run, "addFailedPassages": [again]})
        assert updated["failedOn"] == [again]
        assert updated["failedOnCount"] == 1

        read = await call("get_reception_passage_by_caption", {"caption": passage})
        assert [r["caption"] for r in read["relationships"]["failedIn"]] == [run]

        assert await listed() == [passage]
        assert await listed(notFailedOnUnderVersion="0.4") == []
        assert await listed(notFailedOnBy="analyze-reception-passage@test",
                            notFailedOnUnderVersion="0.4") == []
        assert await listed(notFailedOnUnderVersion="0.5") == [passage]
        assert await listed(notFailedOnBy="analyze-reception-passage@other") == [passage]
    finally:
        await mcp_session.call_tool(
            "delete_reception_passage_analysis_run_by_caption", {"caption": run})
        await mcp_session.call_tool("delete_reception_passage_by_caption", {"caption": passage})
        await mcp_session.call_tool("delete_reception_work_by_caption", {"caption": work})


async def _collect_reception_works(mcp_session, hasCorpusPath, page=1000):
    """Page through list_reception_works and return the captions it yields."""
    captions = []
    offset = 0
    while True:
        args = {"offset": offset, "limit": page}
        if hasCorpusPath is not None:
            args["hasCorpusPath"] = hasCorpusPath
        result = await mcp_session.call_tool("list_reception_works", args)
        rows = result.structuredContent["result"]
        captions.extend(row["caption"] for row in rows)
        if len(rows) < page:
            return captions
        offset += page


@pytest.mark.anyio
async def test_list_reception_works_by_corpus_path(mcp_session):
    timestamp = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")
    matched_caption = f"test_reception_works_MATCHED_{timestamp}"
    unmatched_caption = f"test_reception_works_UNMATCHED_{timestamp}"

    await mcp_session.call_tool(
        "create_reception_work",
        {
            "caption": matched_caption,
            "properties": {
                "corpusPath": "tlg0645_JUSTINUS_MARTYR/tlg0645.001_Apologia/tlg0645.001_Apologia.xml"
            },
        },
    )
    await mcp_session.call_tool("create_reception_work", {"caption": unmatched_caption})

    try:
        matched = await _collect_reception_works(mcp_session, True)
        assert matched_caption in matched
        assert unmatched_caption not in matched

        unmatched = await _collect_reception_works(mcp_session, False)
        assert unmatched_caption in unmatched
        assert matched_caption not in unmatched

        # no filter: every work is listed exactly once
        every = await _collect_reception_works(mcp_session, None)
        assert len(every) == len(set(every)) == len(matched) + len(unmatched)
        assert {matched_caption, unmatched_caption} <= set(every)

        # offset/limit cut consecutive, non-overlapping windows of that same order
        first = await mcp_session.call_tool("list_reception_works", {"offset": 0, "limit": 3})
        second = await mcp_session.call_tool("list_reception_works", {"offset": 2, "limit": 3})
        first_captions = [row["caption"] for row in first.structuredContent["result"]]
        second_captions = [row["caption"] for row in second.structuredContent["result"]]
        assert first_captions == every[:3]
        assert second_captions == every[2:5]

        # the default order is by caption, ascending
        assert every == sorted(every)

        for bad_args in ({"offset": -1}, {"limit": 0}):
            bad_result = await mcp_session.call_tool("list_reception_works", bad_args)
            assert bad_result.isError
    finally:
        for caption in (matched_caption, unmatched_caption):
            delete_result = await mcp_session.call_tool(
                "delete_reception_work_by_caption", {"caption": caption}
            )
            assert delete_result.structuredContent["deleted"] is True


async def _range_captions(mcp_session, args):
    """`(total, captions)` of one `list_reception_passages` call."""
    result = await mcp_session.call_tool("list_reception_passages", args)
    payload = result.structuredContent
    return payload["total"], [p["caption"] for p in payload["passages"]]


@pytest.mark.anyio
async def test_list_reception_passages(mcp_session):
    prefix = "test_passages_by_range"
    timestamp = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")

    work_caption = f"{prefix}_WORK_{timestamp}"
    group_caption = f"{prefix}_GROUP_{timestamp}"
    # Two passages, one reaching the range directly and one only through a group.
    direct_caption = f"{prefix}_A_DIRECT_{timestamp}"
    via_group_caption = f"{prefix}_B_VIA_GROUP_{timestamp}"
    # A deliberately quiet two-verse range — nothing imported refers to it yet, so
    # the pages stay small; the counts are deltas regardless.
    start_verse, end_verse = "Mt 28:20", "Mk 1:1"

    # What the range holds before this test adds to it — the graph carries imported
    # passages too, so every assertion below is a delta, never an absolute count.
    base_with_groups, _ = await _range_captions(
        mcp_session,
        {"startVerseCaption": start_verse, "endVerseCaption": end_verse, "limit": 1},
    )
    base_direct_only, _ = await _range_captions(
        mcp_session,
        {
            "startVerseCaption": start_verse,
            "endVerseCaption": end_verse,
            "includeVerseGroups": False,
            "limit": 1,
        },
    )

    await mcp_session.call_tool(
        "create_reception_work",
        {"caption": work_caption, "properties": {"corpusLocator": '{"none": "test"}'}},
    )
    await mcp_session.call_tool(
        "create_verse_group", {"caption": group_caption, "relationships": {"contains": [end_verse]}}
    )
    for caption, target in ((direct_caption, start_verse), (via_group_caption, group_caption)):
        await mcp_session.call_tool(
            "create_reception_passage",
            {
                "caption": caption,
                "properties": {"reference": target, "sourceKey": f"test:{caption}"},
                "relationships": {"isContainedIn": [work_caption], "refersTo": [target]},
            },
        )

    try:
        total, captions = await _range_captions(
            mcp_session,
            {"startVerseCaption": start_verse, "endVerseCaption": end_verse, "limit": 1000},
        )
        assert total == base_with_groups + 2
        assert {direct_caption, via_group_caption} <= set(captions)
        # the containing work travels with each passage
        page = await mcp_session.call_tool(
            "list_reception_passages",
            {"startVerseCaption": start_verse, "endVerseCaption": end_verse, "limit": 1000},
        )
        mine = next(p for p in page.structuredContent["passages"] if p["caption"] == direct_caption)
        assert mine["receptionWork"]["caption"] == work_caption
        assert mine["receptionWork"]["corpusLocator"] == '{"none":"test"}'
        assert any(t["caption"] == start_verse for t in mine["refersTo"])

        # without the verseGroup hop only the passage naming a verse of the range is left
        direct_total, direct_captions = await _range_captions(
            mcp_session,
            {
                "startVerseCaption": start_verse,
                "endVerseCaption": end_verse,
                "includeVerseGroups": False,
                "limit": 1000,
            },
        )
        assert direct_total == base_direct_only + 1
        assert direct_caption in direct_captions
        assert via_group_caption not in direct_captions

        # a single verse: the end bound defaults to the start
        single_total, single_captions = await _range_captions(
            mcp_session, {"startVerseCaption": start_verse, "limit": 1000}
        )
        assert direct_caption in single_captions
        assert via_group_caption not in single_captions  # its group holds `end_verse` only

        # offset/limit cut consecutive, non-overlapping windows of one stable order
        _, first = await _range_captions(
            mcp_session,
            {"startVerseCaption": start_verse, "endVerseCaption": end_verse, "limit": 2},
        )
        _, second = await _range_captions(
            mcp_session,
            {
                "startVerseCaption": start_verse,
                "endVerseCaption": end_verse,
                "offset": 1,
                "limit": 2,
            },
        )
        assert first == captions[:2]
        assert second == captions[1:3]

        # a page past the end is empty, and still reports the range's total
        past_total, past_captions = await _range_captions(
            mcp_session,
            {"startVerseCaption": start_verse, "endVerseCaption": end_verse, "offset": total + 10},
        )
        assert past_total == total
        assert past_captions == []

        # by work: exactly its two passages, in caption order
        work_total, work_captions = await _range_captions(
            mcp_session, {"receptionWorkCaption": work_caption}
        )
        assert work_total == 2
        assert work_captions == [direct_caption, via_group_caption]

        # work and range combine with AND
        assert await _range_captions(
            mcp_session,
            {"receptionWorkCaption": work_caption, "startVerseCaption": start_verse},
        ) == (1, [direct_caption])
        assert await _range_captions(
            mcp_session,
            {
                "receptionWorkCaption": work_caption,
                "startVerseCaption": end_verse,
                "includeVerseGroups": False,
            },
        ) == (0, [])

        # excluding a target drops the passages referring to it, and only those
        for excluded, left in ((group_caption, direct_caption), (start_verse, via_group_caption)):
            assert await _range_captions(
                mcp_session,
                {"receptionWorkCaption": work_caption, "excludeVerseCaptions": [excluded]},
            ) == (1, [left])
        excluded_total, excluded_captions = await _range_captions(
            mcp_session,
            {
                "startVerseCaption": start_verse,
                "endVerseCaption": end_verse,
                "excludeVerseCaptions": [group_caption],
                "limit": 1000,
            },
        )
        assert direct_caption in excluded_captions
        assert via_group_caption not in excluded_captions
        assert excluded_total < total
        # the match is on the target itself: the group's member verse is another one
        assert await _range_captions(
            mcp_session,
            {"receptionWorkCaption": work_caption, "excludeVerseCaptions": [end_verse]},
        ) == (2, [direct_caption, via_group_caption])
        _, unfiltered_excluding = await _range_captions(
            mcp_session, {"excludeVerseCaptions": [group_caption], "limit": 3}
        )
        assert len(unfiltered_excluding) == 3

        # the corpus link is a property of the containing work; this one has none yet
        by_work = {"receptionWorkCaption": work_caption}
        both = (2, [direct_caption, via_group_caption])
        assert await _range_captions(mcp_session, {**by_work, "hasCorpusPath": False}) == both
        assert await _range_captions(mcp_session, {**by_work, "hasCorpusPath": True}) == (0, [])
        await mcp_session.call_tool(
            "update_reception_work",
            {"caption": work_caption, "properties": {"corpusPath": "test/none.xml"}},
        )
        assert await _range_captions(mcp_session, {**by_work, "hasCorpusPath": True}) == both
        assert await _range_captions(mcp_session, {**by_work, "hasCorpusPath": False}) == (0, [])
        # alone it filters the page without counting
        for has_corpus_path in (True, False):
            result = await mcp_session.call_tool(
                "list_reception_passages", {"hasCorpusPath": has_corpus_path, "limit": 3}
            )
            payload = result.structuredContent
            assert payload["total"] is None
            assert payload["passages"]
            assert all(
                bool(p["receptionWork"]["corpusPath"]) is has_corpus_path
                for p in payload["passages"]
            )

        # the period limit reads the work's dateNotBefore; an undated work passes
        assert await _range_captions(mcp_session, {**by_work, "workDateNotBeforeMax": 500}) == both
        for date, expected in ((400, both), (500, both), (501, (0, []))):
            await mcp_session.call_tool(
                "update_reception_work",
                {"caption": work_caption, "properties": {"dateNotBefore": date}},
            )
            assert await _range_captions(
                mcp_session, {**by_work, "workDateNotBeforeMax": 500}
            ) == expected, date
        # workDateNotAfterMax reads the other end of the dating; a work dated 401–899
        # passes the dateNotBefore limit only, and an undated end passes
        await mcp_session.call_tool(
            "update_reception_work",
            {"caption": work_caption, "properties": {"dateNotBefore": 401}},
        )
        for args, expected in (
            ({"workDateNotAfterMax": 500}, both),  # no dateNotAfter yet
            ({"workDateNotBeforeMax": 500}, both),
        ):
            assert await _range_captions(mcp_session, {**by_work, **args}) == expected, args
        await mcp_session.call_tool(
            "update_reception_work",
            {"caption": work_caption, "properties": {"dateNotAfter": 899}},
        )
        for args, expected in (
            ({"workDateNotBeforeMax": 500}, both),
            ({"workDateNotAfterMax": 500}, (0, [])),
            ({"workDateNotAfterMax": 899}, both),
            ({"workDateNotBeforeMax": 500, "workDateNotAfterMax": 500}, (0, [])),
        ):
            assert await _range_captions(mcp_session, {**by_work, **args}) == expected, args
        await mcp_session.call_tool(
            "update_reception_work",
            {"caption": work_caption, "properties": {"dateNotAfter": 500}},
        )
        assert await _range_captions(mcp_session, {**by_work, "workDateNotAfterMax": 500}) == both
        for args in ({"workDateNotBeforeMax": 500}, {"workDateNotAfterMax": 500}):
            result = await mcp_session.call_tool(
                "list_reception_passages", {**args, "limit": 3}
            )
            assert result.structuredContent["total"] is None
            assert result.structuredContent["passages"]

        # analyses drop a passage only when analyst and version match together
        analyst = f"human:{prefix} {timestamp}"
        analyses = []
        for passage, by, version in (
            (direct_caption, analyst, "0.4"),
            (via_group_caption, analyst, "0.3"),
            (via_group_caption, f"{analyst} other", "0.5"),
        ):
            await anyio.sleep(1.1)  # two analyses of a passage need two seconds
            created = await mcp_session.call_tool(
                "create_reception_passage_analysis",
                {
                    "passageCaption": passage,
                    "analyst": by,
                    "classificationVersion": version,
                },
            )
            analyses.append(created.structuredContent["caption"])
        try:
            for filters, left in (
                ({"notAnalyzedBy": analyst, "notAnalyzedUnderVersion": "0.4"}, [via_group_caption]),
                ({"notAnalyzedBy": analyst, "notAnalyzedUnderVersion": "0.3"}, [direct_caption]),
                # the analyst and the version of two different analyses
                (
                    {"notAnalyzedBy": f"{analyst} other", "notAnalyzedUnderVersion": "0.3"},
                    [direct_caption, via_group_caption],
                ),
                ({"notAnalyzedBy": f"{analyst} other"}, [direct_caption]),
                ({"notAnalyzedBy": analyst}, []),
                ({"notAnalyzedUnderVersion": "0.4"}, [via_group_caption]),
                ({"notAnalyzedBy": "human:nobody"}, [direct_caption, via_group_caption]),
            ):
                assert await _range_captions(mcp_session, {**by_work, **filters}) == (
                    len(left), left,
                ), filters
            # alone they filter the page without counting
            total_alone, page_alone = await _range_captions(
                mcp_session, {"notAnalyzedBy": analyst, "limit": 3}
            )
            assert total_alone is None
            assert len(page_alone) == 3
        finally:
            for caption in analyses:
                await mcp_session.call_tool(
                    "delete_reception_passage_analysis_by_caption", {"caption": caption}
                )

        # no criteria: a page of all passages, neither counted nor sorted
        unfiltered_total, unfiltered = await _range_captions(mcp_session, {"limit": 3})
        assert unfiltered_total is None
        assert len(unfiltered) == 3
        _, shifted = await _range_captions(mcp_session, {"offset": 1, "limit": 2})
        assert shifted == unfiltered[1:]

        bad_args = (
            {"endVerseCaption": end_verse},  # no start
            {"receptionWorkCaption": "No Such Work"},
            {"startVerseCaption": start_verse, "offset": -1},
            {"startVerseCaption": start_verse, "limit": 0},
            {"startVerseCaption": end_verse, "endVerseCaption": start_verse},  # reversed
            {"startVerseCaption": "Ps 1:1", "endVerseCaption": "Ps 150:6"},  # too wide
            {"startVerseCaption": "No Such 1:1"},
            {"excludeVerseCaptions": ["No Such 1"]},
        )
        for args in bad_args:
            bad_result = await mcp_session.call_tool("list_reception_passages", args)
            assert bad_result.isError, args
    finally:
        for tool, caption in (
            ("delete_reception_passage_by_caption", direct_caption),
            ("delete_reception_passage_by_caption", via_group_caption),
            ("delete_verse_group_by_caption", group_caption),
            ("delete_reception_work_by_caption", work_caption),
        ):
            delete_result = await mcp_session.call_tool(tool, {"caption": caption})
            assert delete_result.structuredContent["deleted"] is True


@pytest.mark.anyio
async def test_move_notion_to_group(mcp_session):
    prefix = "test_move_notion_to_group"
    timestamp = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")

    notion_caption = f"{prefix}_NOTION_{timestamp}"
    group_a_caption = f"{prefix}_GROUP_A_{timestamp}"
    group_b_caption = f"{prefix}_GROUP_B_{timestamp}"

    await mcp_session.call_tool("create_notion_group", {"caption": group_a_caption})
    await mcp_session.call_tool("create_notion_group", {"caption": group_b_caption})
    await mcp_session.call_tool(
        "create_notion",
        {"caption": notion_caption, "relationships": {"isContainedIn": [group_a_caption]}},
    )

    try:
        move_result = await mcp_session.call_tool(
            "move_notion_to_group",
            {"notionCaption": notion_caption, "notionGroupCaption": group_b_caption},
        )
        payload = move_result.structuredContent
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        assert payload["moved"] is True
        assert payload["removed_previous_group_edges"] == 1

        notion_vertex = await mcp_session.call_tool("get_notion_by_caption", {"caption": notion_caption})
        rels = notion_vertex.structuredContent.get("relationships", {})
        contained_in = rels.get("isContainedIn", [])
        assert any(e["caption"] == group_b_caption for e in contained_in)
        assert not any(e["caption"] == group_a_caption for e in contained_in)
    finally:
        await mcp_session.call_tool("delete_notion_by_caption", {"caption": notion_caption})
        await mcp_session.call_tool("delete_notion_group_by_caption", {"caption": group_a_caption})
        await mcp_session.call_tool("delete_notion_group_by_caption", {"caption": group_b_caption})

@pytest.mark.anyio
async def test_change_caption(mcp_session):
    prefix = "test_change_caption"
    timestamp = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")

    old_caption = f"{prefix}_OLD_{timestamp}"
    new_caption = f"{prefix}_NEW_{timestamp}"

    create_result = await mcp_session.call_tool("create_notion", {"caption": old_caption})
    created_id = create_result.structuredContent["created"]["internal_id"]

    change_result = await mcp_session.call_tool("change_caption", {"oldCaption": old_caption, "newCaption": new_caption})
    print(json.dumps(change_result.structuredContent, indent=2, ensure_ascii=False))
    assert change_result.structuredContent["updated"] is True
    assert change_result.structuredContent["internal_id"] == created_id
    assert change_result.structuredContent["new_caption"] == new_caption

    delete_result = await mcp_session.call_tool("delete_notion_by_caption", {"caption": new_caption})
    assert delete_result.structuredContent["deleted"] is True


@pytest.mark.anyio
async def test_person_lifecycle(mcp_session):
    prefix = "test_person"
    timestamp = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")

    person_caption = f"{prefix}_PERSON_{timestamp}"
    work_caption = f"{prefix}_WORK_{timestamp}"

    created_result = await mcp_session.call_tool(
        "create_person",
        {"caption": person_caption, "properties": {"shortName": "Test", "nameLatin": "Testus"}},
    )
    created = created_result.structuredContent["created"]

    try:
        assert created["label"] == "person"
        assert created["shortName"] == "Test"

        duplicate = await mcp_session.call_tool("create_person", {"caption": person_caption})
        assert duplicate.isError

        updated = await mcp_session.call_tool(
            "update_person", {"caption": person_caption, "properties": {"abbreviation": "TST"}}
        )
        assert updated.structuredContent["abbreviation"] == "TST"
        assert updated.structuredContent["nameLatin"] == "Testus"

        unknown = await mcp_session.call_tool(
            "update_person", {"caption": person_caption, "properties": {"bogus": "x"}}
        )
        assert unknown.isError

        await mcp_session.call_tool("create_reception_work", {"caption": work_caption})
        await mcp_session.call_tool(
            "create_relationship",
            {"relationship": "writtenBy", "sourceCaption": work_caption, "targetCaption": person_caption},
        )

        person = await mcp_session.call_tool("get_person_by_caption", {"caption": person_caption})
        works = person.structuredContent["relationships"]["writtenBy"]
        assert [w["caption"] for w in works] == [work_caption]

        found = await mcp_session.call_tool("list_persons", {"searchText": person_caption})
        assert [p["caption"] for p in found.structuredContent["result"]] == [person_caption]
    finally:
        await mcp_session.call_tool("delete_reception_work_by_caption", {"caption": work_caption})
        deleted = await mcp_session.call_tool("delete_person_by_caption", {"caption": person_caption})
        assert deleted.structuredContent["deleted"] is True


@pytest.mark.anyio
async def test_merge_vertices(mcp_session):
    ts = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")
    group_a, group_b = f"test_merge_GA_{ts}", f"test_merge_GB_{ts}"
    a, b = f"test_merge_A_{ts}", f"test_merge_B_{ts}"
    i1, i2 = f"test_merge_I1_{ts}", f"test_merge_I2_{ts}"
    run = f"test_merge_RUN_{ts}"

    async def call(tool, arguments):
        result = await mcp_session.call_tool(tool, arguments)
        assert not result.isError, result.content
        return result.structuredContent

    def captions(vertex, relationship):
        return sorted(e["caption"] for e in vertex["relationships"].get(relationship, []))

    try:
        for caption in (i1, i2):
            await call("create_interpretation", {"caption": caption})
        await call("create_notion", {"caption": a, "relationships": {"isSupportedBy": [i1]}})
        await call("create_notion", {"caption": b, "relationships": {
            "isSupportedBy": [i1], "isChallengedBy": [i2], "refersTo": [a]}})
        await call("create_notion_group", {"caption": group_a, "description": "first",
                                           "relationships": {"contains": [a]}})
        await call("create_notion_group", {"caption": group_b, "relationships": {"contains": [b]}})
        await call("update_notion_group", {"caption": group_b, "properties": {"description": "second"}})
        assert (await call("get_notion_group_by_caption", {"caption": group_b}))["description"] == "second"
        await call("create_notion_build_run", {"caption": run, "notions": [
            {"caption": a, "role": "linked"}, {"caption": b, "role": "created"}]})

        for refused in (
            {"type": "notion", "targetCaption": a, "sourceCaptions": [a]},
            {"type": "notion", "targetCaption": a, "sourceCaptions": [i1]},
            {"type": "verse", "targetCaption": "Jn 1:1", "sourceCaptions": ["Jn 1:2"]},
        ):
            assert (await mcp_session.call_tool("merge_vertices", refused)).isError

        merged = await call("merge_vertices", {
            "type": "notion", "targetCaption": a, "sourceCaptions": [b], "description": "both"})
        assert sorted(e["reason"] for e in merged["edgesSkipped"]) == [
            "between the merged vertices", "the target has it", "the target is in a group already"]
        assert len(merged["edgesMoved"]) == 2  # isChallengedBy i2, the run's `created`

        kept = await call("get_notion_by_caption", {"caption": a})
        assert kept["description"] == "both"
        assert captions(kept, "isSupportedBy") == [i1]
        assert captions(kept, "isChallengedBy") == [i2]
        assert captions(kept, "isContainedIn") == [group_a]
        assert (await mcp_session.call_tool("get_notion_by_caption", {"caption": b})).isError
        # the role of the run's edge came along
        read = await call("get_notion_build_run_by_caption", {"caption": run})
        assert read["notions"] == [{"caption": a, "role": "created"}, {"caption": a, "role": "linked"}]
        assert read["notionCount"] == 1

        # merged groups: the notions move over
        await call("merge_vertices", {"type": "notionGroup", "targetCaption": group_b,
                                      "sourceCaptions": [group_a]})
        assert captions(await call("get_notion_group_by_caption", {"caption": group_b}), "contains") == [a]
    finally:
        await mcp_session.call_tool("delete_notion_build_run_by_caption", {"caption": run})
        for caption in (a, b):
            await mcp_session.call_tool("delete_notion_by_caption", {"caption": caption})
        for caption in (group_a, group_b):
            await mcp_session.call_tool("delete_notion_group_by_caption", {"caption": caption})
        for caption in (i1, i2):
            await mcp_session.call_tool("delete_interpretation_by_caption", {"caption": caption})


@pytest.mark.anyio
async def test_move_and_delete_relationships(mcp_session):
    ts = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")
    old, new = f"test_move_OLD_{ts}", f"test_move_NEW_{ts}"
    i1, i2 = f"test_move_I1_{ts}", f"test_move_I2_{ts}"
    run = f"test_move_RUN_{ts}"

    async def call(tool, arguments):
        result = await mcp_session.call_tool(tool, arguments)
        assert not result.isError, result.content
        return result.structuredContent

    def captions(vertex, relationship):
        return sorted(e["caption"] for e in vertex["relationships"].get(relationship, []))

    try:
        for caption in (i1, i2):
            await call("create_interpretation", {"caption": caption})
        await call("create_notion", {"caption": old, "relationships": {"isSupportedBy": [i1, i2]}})
        await call("create_notion", {"caption": new})
        await call("create_notion_build_run", {"caption": run, "notions": [{"caption": old, "role": "split"}]})

        # one missing edge: nothing moves
        refused = await mcp_session.call_tool("move_relationships", {
            "sourceCaption": old, "targetCaption": new, "relationships": [
                {"relationship": "isSupportedBy", "otherCaption": i2},
                {"relationship": "isChallengedBy", "otherCaption": i1}]})
        assert refused.isError
        assert captions(await call("get_notion_by_caption", {"caption": old}), "isSupportedBy") == [i1, i2]

        moved = await call("move_relationships", {
            "sourceCaption": old, "targetCaption": new, "relationships": [
                {"relationship": "isSupportedBy", "otherCaption": i2},
                {"relationship": "isReferredBy", "otherCaption": run}]})
        assert len(moved["edgesMoved"]) == 2
        assert captions(await call("get_notion_by_caption", {"caption": old}), "isSupportedBy") == [i1]
        assert captions(await call("get_notion_by_caption", {"caption": new}), "isSupportedBy") == [i2]
        read = await call("get_notion_build_run_by_caption", {"caption": run})
        assert read["notions"] == [{"caption": new, "role": "split"}]

        deleted = await call("delete_relationships", {"relationships": [
            {"relationship": "isSupportedBy", "sourceCaption": old, "targetCaption": i1},
            {"relationship": "isSupportedBy", "sourceCaption": new, "targetCaption": i2},
            {"relationship": "isSupportedBy", "sourceCaption": new, "targetCaption": i1},
        ]})
        assert [d["deleted_edges"] for d in deleted["result"]] == [1, 1, 0]
    finally:
        await mcp_session.call_tool("delete_notion_build_run_by_caption", {"caption": run})
        for caption in (old, new):
            await mcp_session.call_tool("delete_notion_by_caption", {"caption": caption})
        for caption in (i1, i2):
            await mcp_session.call_tool("delete_interpretation_by_caption", {"caption": caption})


@pytest.mark.anyio
async def test_relationship_reasons(mcp_session):
    ts = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")
    n1, n2 = f"test_reason_N1_{ts}", f"test_reason_N2_{ts}"
    i1, i2, i3 = (f"test_reason_I{k}_{ts}" for k in (1, 2, 3))

    async def call(tool, arguments):
        result = await mcp_session.call_tool(tool, arguments)
        assert not result.isError, result.content
        return result.structuredContent

    def reasons(vertex):
        return sorted((r["relationship"], r["otherCaption"], r["reason"]) for r in vertex.get("reasons", []))

    try:
        for caption in (i1, i2, i3):
            await call("create_interpretation", {"caption": caption})
        await call("create_notion", {
            "caption": n1,
            "relationships": {"isSupportedBy": [i1], "isChallengedBy": [i2]},
            "reasons": {i1: "because one", i2: "because two"}})
        assert reasons(await call("get_notion_by_caption", {"caption": n1})) == [
            ("isChallengedBy", i2, "because two"), ("isSupportedBy", i1, "because one")]

        # a reason only belongs to a supports / challenges edge, and to a linked caption
        bad = await mcp_session.call_tool("create_notion", {
            "caption": f"test_reason_BAD_{ts}", "relationships": {"isSupportedBy": [i1]}, "reasons": {i3: "x"}})
        assert bad.isError
        bad = await mcp_session.call_tool("create_relationship", {
            "relationship": "refersTo", "sourceCaption": n1, "targetCaption": i3, "reason": "x"})
        assert bad.isError

        await call("create_notion", {"caption": n2, "relationships": {"isSupportedBy": [i1]}})
        assert reasons(await call("get_notion_by_caption", {"caption": n2})) == []
        await call("create_relationship", {"relationship": "isSupportedBy", "sourceCaption": n2,
                                           "targetCaption": i3, "reason": "because three"})

        # existing edges get their reason; a missing edge stops everything
        refused = await mcp_session.call_tool("set_relationship_reasons", {"relationships": [
            {"relationship": "isSupportedBy", "sourceCaption": n2, "targetCaption": i1, "reason": "late one"},
            {"relationship": "isChallengedBy", "sourceCaption": n2, "targetCaption": i1, "reason": "none"}]})
        assert refused.isError
        assert reasons(await call("get_notion_by_caption", {"caption": n2})) == [
            ("isSupportedBy", i3, "because three")]
        done = await call("set_relationship_reasons", {"relationships": [
            {"relationship": "isSupportedBy", "sourceCaption": n2, "targetCaption": i1, "reason": "late one"},
            {"relationship": "isSupportedBy", "sourceCaption": n2, "targetCaption": i3, "reason": "because three"}]})
        assert done == {"edgesChecked": 2, "edgesChanged": 1}

        # merging: i1 supports both notions for different reasons, one edge stays, the target's reason
        await call("merge_vertices", {"type": "notion", "targetCaption": n1, "sourceCaptions": [n2]})
        assert reasons(await call("get_notion_by_caption", {"caption": n1})) == [
            ("isChallengedBy", i2, "because two"), ("isSupportedBy", i1, "because one"),
            ("isSupportedBy", i3, "because three")]
    finally:
        for caption in (n1, n2):
            await mcp_session.call_tool("delete_notion_by_caption", {"caption": caption})
        for caption in (i1, i2, i3):
            await mcp_session.call_tool("delete_interpretation_by_caption", {"caption": caption})


@pytest.mark.anyio
async def test_reason_on_reported_reading(mcp_session):
    ts = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")
    i1, i2 = f"test_reported_I1_{ts}", f"test_reported_I2_{ts}"
    passage, analysis = f"test_reported_P_{ts}", None

    async def call(tool, arguments):
        result = await mcp_session.call_tool(tool, arguments)
        assert not result.isError, result.content
        return result.structuredContent

    try:
        for caption in (i1, i2):
            await call("create_interpretation", {"caption": caption})
        await call("create_reception_passage", {"caption": passage})
        analysis = (await call("create_reception_passage_analysis", {
            "passageCaption": passage, "analyst": "human:test", "classificationVersion": "0.4"}))["caption"]
        await call("create_relationship", {"relationship": "refersTo", "sourceCaption": i1,
                                           "targetCaption": analysis, "reason": "only reports it"})
        await call("set_relationship_reasons", {"relationships": [
            {"relationship": "refersTo", "sourceCaption": i1, "targetCaption": analysis, "reason": "reports it"}]})
        read = await call("get_interpretation_by_caption", {"caption": i1})
        assert [(r["relationship"], r["otherCaption"], r["reason"]) for r in read["reasons"]] == [
            ("refersTo", analysis, "reports it")]
        # not on any other refersTo
        bad = await mcp_session.call_tool("create_relationship", {
            "relationship": "refersTo", "sourceCaption": i1, "targetCaption": i2, "reason": "x"})
        assert bad.isError
    finally:
        await mcp_session.call_tool("delete_reception_passage_analysis_by_caption", {"caption": analysis})
        await mcp_session.call_tool("delete_reception_passage_by_caption", {"caption": passage})
        for caption in (i1, i2):
            await mcp_session.call_tool("delete_interpretation_by_caption", {"caption": caption})


@pytest.mark.anyio
async def test_notion_run_analysis_hash(mcp_session):
    ts = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")
    i1, i2 = f"Jn 1:22: test_hash1 {ts}", f"Jn 1:23: test_hash2 {ts}"
    run = f"test_hash_RUN_{ts}"

    async def call(tool, arguments):
        result = await mcp_session.call_tool(tool, arguments)
        assert not result.isError, result.content
        return result.structuredContent

    async def analyses():
        listed = await call("list_interpretations", {"searchText": f"test_hash", "includeNotionAnalyses": True})
        return {i["caption"]: [(a["run"], a["hash"]) for a in i["notionAnalyses"]]
                for i in listed["result"] if ts in i["caption"]}

    try:
        for c, v in ((i1, "Jn 1:22"), (i2, "Jn 1:23")):
            await call("create_interpretation", {"caption": c, "relationships": {"refersTo": [v]}})
        assert await analyses() == {i1: [], i2: []}
        await call("create_notion_build_run", {
            "caption": run, "interpretationCaptions": [{"caption": i1, "hash": "h1"}, i2]})
        assert await analyses() == {i1: [(run, "h1")], i2: [(run, "")]}

        # an edge that exists gets the hash, and no second edge is made
        updated = await call("update_notion_build_run", {
            "caption": run, "addInterpretationCaptions": [{"caption": i1, "hash": "h2"}, {"caption": i2, "hash": "h3"}]})
        assert updated["interpretationCount"] == 2
        assert updated["interpretationHashes"] == {i1: "h2", i2: "h3"}
        assert await analyses() == {i1: [(run, "h2")], i2: [(run, "h3")]}

        refused = await mcp_session.call_tool("update_notion_build_run", {
            "caption": run, "addInterpretationCaptions": [{"caption": i1, "hash": ""}]})
        assert refused.isError

        # a changed interpretation is taken again: its stale edge is withdrawn
        deleted = await call("delete_relationships", {"relationships": [
            {"relationship": "analyzes", "sourceCaption": run, "targetCaption": i1}]})
        assert [d["deleted_edges"] for d in deleted["result"]] == [1]
        assert await analyses() == {i1: [], i2: [(run, "h3")]}
    finally:
        await mcp_session.call_tool("delete_notion_build_run_by_caption", {"caption": run})
        for c in (i1, i2):
            await mcp_session.call_tool("delete_interpretation_by_caption", {"caption": c})


@pytest.mark.anyio
async def test_notion_build_run_lifecycle(mcp_session):
    ts = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")
    made, by_hand = f"test_nb_MADE_{ts}", f"test_nb_HAND_{ts}"
    group, other = f"test_nb_GROUP_{ts}", f"test_nb_OTHER_{ts}"
    # created in the reverse of the verses' order
    later, earlier = f"Jn 1:23: test_nb {ts}", f"Jn 1:22: test_nb {ts}"
    run = f"test_nb_RUN_{ts}"

    async def call(tool, arguments):
        result = await mcp_session.call_tool(tool, arguments)
        assert not result.isError, result.content
        return result.structuredContent

    async def interpretations(**arguments):
        listed = await call("list_interpretations", {"searchText": f"test_nb {ts}", **arguments})
        return [i["caption"] for i in listed["result"]]

    try:
        await call("create_interpretation", {"caption": later, "relationships": {"refersTo": ["Jn 1:23"]}})
        await call("create_interpretation", {"caption": earlier, "relationships": {"refersTo": ["Jn 1:22"]}})
        await call("create_notion", {"caption": made, "description": "d",
                                     "relationships": {"isSupportedBy": [later]}})
        await call("create_notion", {"caption": by_hand})
        await call("create_notion_group", {"caption": group, "relationships": {"contains": [made]}})
        await call("create_notion_group", {"caption": other})
        await call("create_relationships", {"relationships": [
            {"relationship": "refersTo", "sourceCaption": other, "targetCaption": made, "reason": "an example"}]})

        assert await interpretations() == [earlier, later]
        assert await interpretations(offset=1) == [later]
        assert await interpretations(startVerseCaption="Jn 1:23") == [later]
        assert await interpretations(withNotionBuildRun=False) == [earlier, later]

        created = await call("create_notion_build_run", {
            "caption": run, "startedAt": "2026-12-11T15:00:00+03:00",
            "properties": {"runStatus": "running", "mode": "initial", "interpretationsSelected": 2},
            "notions": [{"caption": made, "role": "created"}],
            "notionGroups": [{"caption": group, "role": "created"}],
            "interpretationCaptions": [later],
        })
        assert created["label"] == "notionBuildRun"
        assert created["startedAt"] == "2026-12-11T12:00:00Z"
        assert created["interpretationsSelected"] == 2
        assert created["notionGroups"] == [{"caption": group, "role": "created"}]
        assert await interpretations(withNotionBuildRun=False) == [earlier]
        assert await interpretations(withNotionBuildRun=True) == [later]

        listed = await call("list_notions", {
            "searchText": ts, "createdByRun": True, "includeDescription": True,
            "includeGroup": True, "includeCounts": True, "includeRuns": True})
        assert listed["total"] == 1
        notion = listed["notions"][0]
        assert (notion["caption"], notion["description"], notion["groups"]) == (made, "d", [group])
        assert notion["referencedBy"] == [{"caption": other, "reason": "an example"}]
        assert (notion["supportingCount"], notion["challengingCount"]) == (1, 0)
        assert notion["runs"] == [{"caption": run, "role": "created"}]
        others = await call("list_notions", {"searchText": ts, "createdByRun": False})
        assert [n["caption"] for n in others["notions"]] == [by_hand]
        assert (await call("list_notions", {"searchText": ts}))["total"] == 2

        updated = await call("update_notion_build_run", {
            "caption": run,
            "properties": {"runStatus": "completed", "costUsd": 0.05,
                           "changes": {"deleted": ["x"]}, "interpretationsSelected": None},
            "addNotions": [{"caption": made, "role": "created"}, {"caption": made, "role": "linked"}],
            "addInterpretationCaptions": [earlier, later],
        })
        assert updated["runStatus"] == "completed" and updated["costUsd"] == 0.05
        assert json.loads(updated["changes"]) == {"deleted": ["x"]}
        assert "interpretationsSelected" not in updated
        assert [n["role"] for n in updated["notions"]] == ["created", "linked"]  # no edge twice
        assert updated["interpretationCount"] == 2

        for refused in (
            {"caption": run, "addNotions": [{"caption": made, "role": "invented"}]},
            {"caption": run, "addNotionGroups": [{"caption": group, "role": "linked"}]},
            {"caption": run, "properties": {"mode": "regroup"}},
            {"caption": run, "properties": {"changes": "not json"}},
        ):
            assert (await mcp_session.call_tool("update_notion_build_run", refused)).isError, refused

        runs = await call("list_notion_build_runs", {"limit": 1000})
        mine = {r["caption"]: r for r in runs["runs"]}[run]
        assert (mine["notionCount"], mine["notionGroupCount"], mine["interpretationCount"]) == (1, 1, 2)

        await call("delete_notion_build_run_by_caption", {"caption": run})
        await call("get_notion_by_caption", {"caption": made})
    finally:
        await mcp_session.call_tool("delete_notion_build_run_by_caption", {"caption": run})
        for caption in (made, by_hand):
            await mcp_session.call_tool("delete_notion_by_caption", {"caption": caption})
        for c in (group, other):
            await mcp_session.call_tool("delete_notion_group_by_caption", {"caption": c})
        for caption in (later, earlier):
            await mcp_session.call_tool("delete_interpretation_by_caption", {"caption": caption})


@pytest.mark.anyio
async def test_corrections(mcp_session):
    """createdAt / createdBy on creation; a declared correction journaled at both ends of an
    edge; ordinary changes left out of the journal; merge carries the absorbed journal."""
    stamp = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")
    a, b, c = (f"test_corrections_{x}_{stamp}" for x in "ABC")
    by = "user:test"

    async def call(tool, args):
        result = await mcp_session.call_tool(tool, args)
        assert not result.isError, result.content
        return result.structuredContent

    async def notion(caption):
        return await call("get_notion_by_caption", {"caption": caption})

    try:
        created = (await call("create_notion", {"caption": a, "createdBy": by}))["created"]
        assert created["createdBy"] == by and created["createdAt"].endswith("Z")
        assert created["correctionCount"] == 0
        await call("create_notion", {"caption": b})
        await call("create_notion", {"caption": c})

        # ordinary work: no journal
        await call("update_notion", {"caption": a, "properties": {"description": "first"}})
        assert "correctionLog" not in await notion(a)

        # the journal's fields are the server's
        refused = await mcp_session.call_tool(
            "update_notion", {"caption": a, "properties": {"correctionCount": 5}})
        assert refused.isError

        # a declared correction of a property
        out = await call("update_notion", {"caption": a, "properties": {"description": "second"},
                                           "correction": {"by": by, "description": "Wrong claim."}})
        assert out["corrections"][0]["fields"] == ["description"]
        read = await notion(a)
        assert read["correctionCount"] == 1 and read["correctedBy"] == by
        assert read["correctionLog"].endswith("· user:test · description\nWrong claim.")

        # an edge, journaled at both ends, each from its side
        await call("create_relationship", {
            "relationship": "isSupportedBy", "sourceCaption": a, "targetCaption": b,
            "correction": {"by": by, "description": "Missing support."}})
        read_a, read_b = await notion(a), await notion(b)
        assert read_a["correctedFields"] == "description, edges:isSupportedBy"
        assert f'+ isSupportedBy "{b}"' in read_a["correctionLog"]
        assert read_b["correctedFields"] == "edges:supports"
        assert f'+ supports "{a}"' in read_b["correctionLog"]

        await call("set_relationship_reasons", {"relationships": [{
            "relationship": "isSupportedBy", "sourceCaption": a, "targetCaption": b, "reason": "why"}],
            "correction": {"by": by, "description": "Reason given."}})
        assert f'~ isSupportedBy "{b}" · reason: — → "why"' in (await notion(a))["correctionLog"]

        # a rename keeps the old caption
        await call("change_caption", {"oldCaption": c, "newCaption": c + "+",
                                      "correction": {"by": by, "description": "Typo."}})
        c += "+"
        assert "caption: " in (await notion(c))["correctionLog"]

        # merge: the absorbed journal is carried over
        out = await call("merge_vertices", {"type": "notion", "targetCaption": b, "sourceCaptions": [c],
                                            "correction": {"by": by, "description": "Duplicate."}})
        read_b = await notion(b)
        assert "merged" in read_b["correctedFields"].split(", ")
        assert "> " in read_b["correctionLog"] and read_b["correctionCount"] == 3
        c = None
    finally:
        for caption in (a, b, c):
            if caption:
                await mcp_session.call_tool("delete_notion_by_caption", {"caption": caption})


@pytest.mark.anyio
async def test_test_lifecycle(mcp_session):
    ts = datetime.datetime.now().strftime("%d.%m.%Y %H:%M:%S")
    interp, other = f"Jn 1:29: test_test_I {ts}", f"Jn 1:29: test_test_OTHER {ts}"
    notion = f"test_test_N {ts}"
    kind = "test-case-a"

    async def call(tool, arguments):
        result = await mcp_session.call_tool(tool, arguments)
        assert not result.isError, result.content
        return result.structuredContent

    async def refused(tool, arguments):
        result = await mcp_session.call_tool(tool, arguments)
        assert result.isError, result.structuredContent
        return result

    made: list[str] = []
    try:
        await call("create_interpretation", {"caption": interp, "description": "Claim: one",
                                             "relationships": {"refersTo": ["Jn 1:29"]}})
        await call("create_interpretation", {"caption": other})
        await call("create_notion", {"caption": notion, "relationships": {"isSupportedBy": [interp]},
                                     "reasons": {interp: "because"}})

        test = await call("create_test", {
            "targetType": "interpretation", "targetCaption": interp, "testKind": kind,
            "tester": "user:tester", "method": "by hand", "results": [
                {"field": "caption", "verdict": "passed"},
                {"field": "description", "verdict": "failed", "reason": "too short"},
                {"field": "edges:supports", "verdict": "doubtful", "reason": "not sure"},
            ]})
        made.append(test["caption"])
        assert test["caption"] == f"{interp} · {kind} @ {test['createdAt']}"
        assert test["testStatus"] == "failed"
        assert test["testedFields"] == "caption, description, edges:supports"
        assert (test["passedFields"], test["failedFields"], test["doubtfulFields"]) == \
            ("caption", "description", "edges:supports")
        assert test["results"][1] == {"field": "description", "verdict": "failed", "reason": "too short"}
        snap = test["snapshot"]
        assert snap["type"] == "interpretation" and snap["caption"] == interp
        assert snap["properties"]["description"] == "Claim: one"
        assert {"relationship": "supports", "otherType": "notion", "otherCaption": notion,
                "properties": {"reason": "because"}} in snap["edges"]
        assert test["target"]["caption"] == interp and test["targetChanged"] is False

        # the target reads its test
        read = await call("get_interpretation_by_caption", {"caption": interp})
        assert [e["caption"] for e in read["relationships"]["isTestedBy"]] == [test["caption"]]

        # a second test does not change the first one's target
        second = await call("create_test", {
            "targetType": "interpretation", "targetCaption": interp, "testKind": "test-case-b",
            "tester": "claude:some-model", "results": [{"field": "edges:refersTo", "verdict": "passed"}]})
        made.append(second["caption"])
        assert second["testStatus"] == "passed" and "failedFields" not in second
        again = await call("get_test_by_caption", {"caption": test["caption"]})
        assert again["targetChanged"] is False

        # a content change does
        await call("update_interpretation", {"caption": interp, "properties": {"description": "Claim: two"}})
        again = await call("get_test_by_caption", {"caption": test["caption"]})
        assert again["targetChanged"] is True
        assert again["snapshot"]["properties"]["description"] == "Claim: one"

        listed = await call("list_tests", {"targetCaption": interp})
        assert [t["caption"] for t in listed["tests"]] == [second["caption"], test["caption"]]
        listed = await call("list_tests", {"targetCaption": interp, "field": "description", "verdict": "failed"})
        assert [t["caption"] for t in listed["tests"]] == [test["caption"]]
        listed = await call("list_tests", {"targetCaption": interp, "testKind": "test-case-b"})
        assert [t["caption"] for t in listed["tests"]] == [second["caption"]]
        listed = await call("list_tests", {"targetCaption": interp, "testStatus": "failed"})
        assert [t["caption"] for t in listed["tests"]] == [test["caption"]]

        # wrong results are refused
        base = {"targetType": "interpretation", "targetCaption": interp, "testKind": kind, "tester": "user:tester"}
        await refused("create_test", {**base, "results": [{"field": "description", "verdict": "failed"}]})
        await refused("create_test", {**base, "results": [{"field": "nope", "verdict": "passed"}]})
        await refused("create_test", {**base, "results": [{"field": "caption", "verdict": "maybe"}]})
        await refused("create_test", {**base, "results": [
            {"field": "caption", "verdict": "passed"}, {"field": "caption", "verdict": "failed", "reason": "x"}]})
        await refused("create_test", {**base, "tester": "tester", "results": [{"field": "caption", "verdict": "passed"}]})
        await refused("create_test", {**base, "results": []})

        # the tests edge is not made, moved or deleted by hand
        await refused("create_relationship", {"relationship": "tests", "sourceCaption": test["caption"],
                                              "targetCaption": other})
        await refused("delete_relationships", {"relationships": [
            {"relationship": "tests", "sourceCaption": test["caption"], "targetCaption": interp}]})
        await refused("move_relationships", {"sourceCaption": interp, "targetCaption": other, "relationships": [
            {"relationship": "isTestedBy", "otherCaption": test["caption"]}]})

        # a deleted target leaves its tests orphaned
        await call("delete_interpretation_by_caption", {"caption": interp})
        orphan = await call("get_test_by_caption", {"caption": test["caption"]})
        assert orphan["target"] is None and orphan["targetChanged"] is None
        assert orphan["targetCaption"] == interp
        listed = await call("list_tests", {"targetCaption": interp, "orphaned": True})
        assert sorted(t["caption"] for t in listed["tests"]) == sorted(made)
        assert all(t["target"] is None for t in listed["tests"])
    finally:
        for c in made:
            await mcp_session.call_tool("delete_test_by_caption", {"caption": c})
        await mcp_session.call_tool("delete_notion_by_caption", {"caption": notion})
        for c in (interp, other):
            await mcp_session.call_tool("delete_interpretation_by_caption", {"caption": c})
