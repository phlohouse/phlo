"""Provider-neutral data product authority for Phlo core.

Provides one canonical data product identity (``candidate:<table_id>`` /
``<table_id>``), the pipeline and
publication state machines, a pure versioned project-configured policy
evaluator, neutral evidence and durable state-store capability interfaces,
and the core transition service over injected capabilities. Providers feed
evidence and storage through the interfaces; nothing here imports a provider.
Imported by later surfaces (API, Observatory read models, CLI pipeline
commands) once they dispatch through core read models and transitions.
"""

from phlo.data_product.evidence import (
    EVIDENCE_STATUS_MISSING,
    EVIDENCE_STATUS_PRESENT,
    DataProductEvidenceSource,
    EvidenceRecord,
)
from phlo.data_product.models import (
    CANDIDATE_ID_PREFIX,
    DATA_PRODUCT_STATE_SCHEMA_VERSION,
    FINAL_REVIEW_STATES,
    PUBLICATION_ACTIONS,
    PUBLICATION_TRANSITIONS,
    REVIEW_ACTIONS,
    REVIEW_STATE_OPEN,
    REVIEW_TRANSITIONS,
    TERMINAL_PUBLICATION_STATES,
    CandidateRecord,
    DataProductRecord,
    DataProductStateRecord,
    PublicationState,
    ReviewState,
    TransitionAuditEvent,
    TransitionOutcome,
    TransitionRequest,
    TransitionStatus,
    candidate_product_id,
    data_product_table_id,
    is_candidate_product_id,
)
from phlo.data_product.policy import (
    DataProductPolicy,
    EvidenceCondition,
    MissingEvidence,
    PolicyFinding,
    PolicyRule,
    PolicyVerdict,
    TransitionPolicy,
    evaluate_policy,
)
from phlo.data_product.service import (
    DataProductPolicySource,
    DataProductService,
    StaticPolicySource,
)
from phlo.data_product.store import (
    CommittedAction,
    DataProductStateStore,
    StoreWrite,
    StoreWriteResult,
    StoreWriteStatus,
    state_store_namespace,
)

__all__ = [
    "CANDIDATE_ID_PREFIX",
    "DATA_PRODUCT_STATE_SCHEMA_VERSION",
    "EVIDENCE_STATUS_MISSING",
    "EVIDENCE_STATUS_PRESENT",
    "PUBLICATION_ACTIONS",
    "PUBLICATION_TRANSITIONS",
    "TERMINAL_PUBLICATION_STATES",
    "FINAL_REVIEW_STATES",
    "REVIEW_ACTIONS",
    "REVIEW_STATE_OPEN",
    "REVIEW_TRANSITIONS",
    "CandidateRecord",
    "CommittedAction",
    "DataProductEvidenceSource",
    "DataProductPolicy",
    "DataProductPolicySource",
    "DataProductRecord",
    "DataProductService",
    "DataProductStateRecord",
    "DataProductStateStore",
    "EvidenceCondition",
    "EvidenceRecord",
    "MissingEvidence",
    "PolicyFinding",
    "PolicyRule",
    "PolicyVerdict",
    "PublicationState",
    "StaticPolicySource",
    "StoreWrite",
    "StoreWriteResult",
    "StoreWriteStatus",
    "TransitionAuditEvent",
    "TransitionOutcome",
    "TransitionPolicy",
    "TransitionRequest",
    "TransitionStatus",
    "ReviewState",
    "candidate_product_id",
    "data_product_table_id",
    "evaluate_policy",
    "is_candidate_product_id",
    "state_store_namespace",
]
