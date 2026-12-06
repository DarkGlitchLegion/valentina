from models.report import ReportModel


class ReportService:
    def __init__(self, model: ReportModel | None = None) -> None:
        self.model = model or ReportModel()

    def run(self, request_text: str) -> str:
        return self.model.generate(request_text)
