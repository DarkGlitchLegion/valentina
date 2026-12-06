from models.maintain_access import MaintainAccessModel


class MaintainAccessService:
    def __init__(self, model: MaintainAccessModel | None = None) -> None:
        self.model = model or MaintainAccessModel()

    def run(self, request_text: str) -> str:
        return self.model.generate(request_text)
