"""A2A 1.0 immediate-response facade. The document workflow owns decisions."""

import anyio
from a2a.helpers import new_data_message
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentSkill,
    HTTPAuthSecurityScheme,
    SecurityRequirement,
    SecurityScheme,
)
from a2a.utils.errors import InvalidParamsError, UnsupportedOperationError

from app.copilot import CopilotError, CopilotRequest, CopilotService
from app.delegation import protected_payload
from app.privacy import personal_hints


class DocumentAgentExecutor(AgentExecutor):
    def __init__(self, service: CopilotService):
        self.service = service

    async def execute(self, context: RequestContext, event_queue: EventQueue):
        message = context.message
        if message is None or len(message.parts) != 1 or not message.parts[0].HasField("text"):
            raise InvalidParamsError(
                message="Передайте один текстовый JSON с question и document_ids. Внешние файлы и URL не загружаются."
            )
        text = context.get_user_input()
        if len(text) > 4000:
            raise InvalidParamsError(message="Превышен размер задания.")
        try:
            request = CopilotRequest.model_validate_json(text)
        except ValueError:
            raise InvalidParamsError(
                message="Задание не соответствует схеме question/document_ids/use_model."
            ) from None
        if request.use_model and not self.service.config.allow_delegated_model_calls:
            raise InvalidParamsError(
                message="Модельные вызовы для внешнего делегирования отключены политикой."
            )
        try:
            result = await anyio.to_thread.run_sync(self.service.ask, request)
        except CopilotError as error:
            raise InvalidParamsError(message=error.message) from None
        public = await anyio.to_thread.run_sync(
            protected_payload,
            {k: result[k] for k in ("id", "answer", "citations", "sources", "actions", "mode", "revisions")},
            self.service.settings,
            [
                v
                for i in request.document_ids
                for v in personal_hints(self.service.store.get(i)["result"]["fields"])
            ],
        )
        await event_queue.enqueue_event(
            new_data_message(
                public,
                context_id=context.context_id,
            )
        )

    async def cancel(self, context: RequestContext, event_queue: EventQueue):
        raise UnsupportedOperationError(
            message="Агент отвечает одним сообщением; долгоживущие A2A-задачи и отмена не поддерживаются."
        )


def attach_a2a(app, service: CopilotService):
    card = AgentCard(
        name="ЭнергоДело: документный помощник",
        description="Объяснение обработанных судебных документов с источниками и проверками. Локальный прототип, без изменения реквизитов и отправки писем через делегирование.",
        version="2.0",
        security_schemes={
            "service_key": SecurityScheme(http_auth_security_scheme=HTTPAuthSecurityScheme(scheme="Bearer"))
        },
        security_requirements=[SecurityRequirement(schemes={"service_key": {"list": []}})],
        default_input_modes=["application/json"],
        default_output_modes=["application/json"],
        capabilities=AgentCapabilities(streaming=False, push_notifications=False),
        supported_interfaces=[
            AgentInterface(
                protocol_binding="JSONRPC",
                url=service.settings.public_base_url + "/a2a",
                protocol_version="1.0",
            )
        ],
        skills=[
            AgentSkill(
                id="document_copilot",
                name="Разбор судебного документа",
                description="Проверить спорные реквизиты, источники сумм, пропуски и основания юридического маршрута по существующим document_ids.",
                tags=["judicial-documents", "evidence", "review"],
                examples=['{"question":"Что проверить?","document_ids":["DOCUMENT_ID"],"use_model":false}'],
            )
        ],
    )
    handler = DefaultRequestHandler(
        agent_executor=DocumentAgentExecutor(service), task_store=InMemoryTaskStore(), agent_card=card
    )
    app.router.routes.extend(create_agent_card_routes(card))
    app.router.routes.extend(create_jsonrpc_routes(handler, "/a2a"))
