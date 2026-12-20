from abc import ABC, abstractmethod
from investment_system.common.schemas import AnalysisRequest, AnalysisResult

class AnalysisDepartment(ABC):
    name: str

    @abstractmethod
    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        raise NotImplementedError
