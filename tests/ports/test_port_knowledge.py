import pytest
from support.harness import Harness

from deskagent.contracts import Agent, ArticleId, RequestContext, ServiceId
from deskagent.ports import InvalidRequest, NotFound

CTX = RequestContext(client=Agent.TRIAGE)


async def test_knowledge_lists_the_articles_for_a_service(harness: Harness) -> None:
    articles = await harness.ports.knowledge.articles(CTX, ServiceId("SVC-1"))

    assert [article.kb_id for article in articles] == ["KB-1"]


async def test_knowledge_reads_the_article_text(harness: Harness) -> None:
    article = await harness.ports.knowledge.article(CTX, ArticleId("KB-1"))

    assert article.text.startswith("Applies to: all laptops.")


async def test_knowledge_refuses_an_unknown_service(harness: Harness) -> None:
    with pytest.raises(InvalidRequest):
        await harness.ports.knowledge.articles(CTX, ServiceId("SVC-9"))


async def test_knowledge_raises_not_found_for_an_unknown_article(harness: Harness) -> None:
    with pytest.raises(NotFound):
        await harness.ports.knowledge.article(CTX, ArticleId("KB-9"))
