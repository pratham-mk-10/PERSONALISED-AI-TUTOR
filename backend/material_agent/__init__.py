from .adapter import BaseLLMAdapter, GeminiFlashAdapter, MistralAdapter, ResilientLLMAdapter
from .cache import SessionMaterialCache
from .parser import DocumentParser
from .schema import SlideDeck, SlideItem, VisualWidget
from .service import MaterialTutorAgent
from .vector_store import (
    BaseEmbeddingProvider,
    ChunkRecord,
    InMemoryVectorIndex,
    OnnxEmbeddingProvider,
    RetrievedChunk,
)

__all__ = [
    "BaseLLMAdapter",
    "GeminiFlashAdapter",
    "MistralAdapter",
    "ResilientLLMAdapter",
    "SessionMaterialCache",
    "DocumentParser",
    "MaterialTutorAgent",
    "BaseEmbeddingProvider",
    "InMemoryVectorIndex",
    "OnnxEmbeddingProvider",
    "ChunkRecord",
    "RetrievedChunk",
    "VisualWidget",
    "SlideItem",
    "SlideDeck",
]

