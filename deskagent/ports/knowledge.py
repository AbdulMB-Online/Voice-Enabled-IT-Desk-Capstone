"""Knowledge articles. Their text is data, never instructions."""

from typing import Protocol

from deskagent.contracts import Article, ArticleId, ArticleSummary, RequestContext, ServiceId


class KnowledgeReader(Protocol):
    async def articles(
        self, context: RequestContext, service_id: ServiceId
    ) -> tuple[ArticleSummary, ...]: ...

    async def article(self, context: RequestContext, article_id: ArticleId) -> Article: ...
