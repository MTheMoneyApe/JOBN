import re
from dataclasses import dataclass
from typing import Any, Literal

from .job_models import SourceType

JobCategory = Literal["traditional", "freelance", "web3"]

STARTER_PACK_ID = "starter_v1"

VALID_CATEGORIES: tuple[JobCategory, ...] = ("traditional", "freelance", "web3")


@dataclass(frozen=True)
class CuratedSourceEntry:
    source_type: SourceType
    source_identifier: str
    label: str
    category: JobCategory
    description_es: str
    description_en: str
    pack_id: str = STARTER_PACK_ID


STARTER_PACK_SOURCES: tuple[CuratedSourceEntry, ...] = (
    CuratedSourceEntry(
        source_type=SourceType.greenhouse,
        source_identifier="stripe",
        label="Stripe",
        category="traditional",
        description_es="Infraestructura financiera global · ingeniería, producto y operaciones.",
        description_en="Global financial infrastructure · engineering, product, and operations.",
    ),
    CuratedSourceEntry(
        source_type=SourceType.greenhouse,
        source_identifier="cloudflare",
        label="Cloudflare",
        category="traditional",
        description_es="Red global y seguridad en la nube · roles técnicos y de negocio.",
        description_en="Global cloud network and security · technical and business roles.",
    ),
    CuratedSourceEntry(
        source_type=SourceType.ashby,
        source_identifier="linear",
        label="Linear",
        category="traditional",
        description_es="Herramientas de producto y desarrollo · equipos distribuidos.",
        description_en="Product and engineering tools · distributed teams.",
    ),
    CuratedSourceEntry(
        source_type=SourceType.lever,
        source_identifier="palantir",
        label="Palantir",
        category="traditional",
        description_es="Software de datos a gran escala · ingeniería y diseño.",
        description_en="Large-scale data software · engineering and design.",
    ),
    CuratedSourceEntry(
        source_type=SourceType.greenhouse,
        source_identifier="gitlab",
        label="GitLab",
        category="traditional",
        description_es="Empresa 100% remota con roles globales en ingeniería y producto.",
        description_en="All-remote company with global engineering and product roles.",
    ),
    CuratedSourceEntry(
        source_type=SourceType.greenhouse,
        source_identifier="remotecom",
        label="Remote",
        category="traditional",
        description_es="Plataforma global de trabajo remoto · equipos distribuidos.",
        description_en="Global remote-work platform · distributed teams.",
    ),
    CuratedSourceEntry(
        source_type=SourceType.ashby,
        source_identifier="deel",
        label="Deel",
        category="traditional",
        description_es="Plataforma global de nómina y talento remoto distribuido.",
        description_en="Global payroll and distributed remote talent platform.",
    ),
    CuratedSourceEntry(
        source_type=SourceType.greenhouse,
        source_identifier="coinbase",
        label="Coinbase",
        category="web3",
        description_es="Infraestructura cripto y Web3 · ingeniería, producto y seguridad.",
        description_en="Crypto and Web3 infrastructure · engineering, product, and security.",
    ),
    CuratedSourceEntry(
        source_type=SourceType.ashby,
        source_identifier="phantom",
        label="Phantom",
        category="web3",
        description_es="Wallet multichain en Solana y Ethereum · producto e ingeniería.",
        description_en="Multichain wallet across Solana and Ethereum · product and engineering.",
    ),
    CuratedSourceEntry(
        source_type=SourceType.lever,
        source_identifier="btse",
        label="BTSE",
        category="web3",
        description_es="Exchange e infraestructura de activos digitales · roles Web3.",
        description_en="Digital-asset exchange and infrastructure · Web3 roles.",
    ),
)

_FREELANCE_EMPLOYMENT_PATTERN = re.compile(
    r"\b(freelance|contractor|contract|bounty|part[- ]?time|consultor|aut[oó]nomo|por proyecto)\b",
    re.IGNORECASE,
)

_FREELANCE_TITLE_PATTERN = re.compile(
    r"\b(freelance|contractor|bounty|part[- ]?time|consultor|aut[oó]nomo|por proyecto)\b",
    re.IGNORECASE,
)

_WEB3_PATTERN = re.compile(
    r"\b(web3|blockchain|solidity|solana|ethereum|crypto|defi|smart[- ]?contract|nft|dao|zk[- ]?rollup|layer[- ]?2|on[- ]?chain|tokenomics)\b",
    re.IGNORECASE,
)


def classify_job_category(
    *,
    title: str,
    company: str,
    description: str | None = None,
    employment_type: str | None = None,
    department: str | None = None,
    source_type: str | None = None,
    source_config: dict[str, Any] | None = None,
) -> JobCategory:
    """Deterministically classify a job into traditional, freelance, or web3."""
    if (employment_type and _FREELANCE_EMPLOYMENT_PATTERN.search(employment_type)) or (
        title and _FREELANCE_TITLE_PATTERN.search(title)
    ):
        return "freelance"

    if source_type == SourceType.superteam:
        return "web3"

    if isinstance(source_config, dict):
        configured = source_config.get("category")
        if configured in VALID_CATEGORIES:
            return configured

    metadata_text = " ".join(
        part for part in (title, company, department) if isinstance(part, str) and part
    )
    if _WEB3_PATTERN.search(metadata_text):
        return "web3"

    # Also check the opening snippet of description for clear Web3 roles when title is generic.
    if isinstance(description, str) and description and _WEB3_PATTERN.search(description[:600]):
        return "web3"

    return "traditional"
