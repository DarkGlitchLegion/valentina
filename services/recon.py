from models.recon import ReconModel


class ReconService:
    def __init__(self, model: ReconModel | None = None) -> None:
        self.model = model or ReconModel()

    def run(self, request_text: str) -> str:
        return self.model.generate(request_text)
