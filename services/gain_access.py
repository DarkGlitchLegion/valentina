from models.gain_access import GainAccessModel


class GainAccessService:
    def __init__(self, model: GainAccessModel | None = None) -> None:
        self.model = model or GainAccessModel()

    def run(self, request_text: str) -> str:
        return self.model.generate(request_text)
