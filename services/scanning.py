from models.scanning import ScanningModel


class ScanningService:
    def __init__(self, model: ScanningModel | None = None) -> None:
        self.model = model or ScanningModel()

    def run(self, request_text: str) -> str:
        return self.model.generate(request_text)
