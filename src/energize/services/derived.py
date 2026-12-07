"""Derived (calculated) values from extracted fields.

Build rule 4: calculated values never come from a model. LLM-01 reports what a document states
(e.g. five inverters of 1.0 MW each); code calculates the total (5.0 MW) and shows the formula.
"""

from __future__ import annotations

import math

from energize.config import DocumentExtractionConfig
from energize.domain.common import ValueOrigin
from energize.domain.findings import DocumentExtraction, ExtractedValue
from energize.services.numeric import q


def add_derived_values(
    extraction: DocumentExtraction, cfg: DocumentExtractionConfig
) -> DocumentExtraction:
    values = [v for v in extraction.values if v.origin != ValueOrigin.CALCULATED]
    for d in cfg.derived:
        inputs = [extraction.get(name) for name in d.product_of]
        usable = all(
            v is not None and v.found and isinstance(v.value, (int, float)) for v in inputs
        )
        if usable:
            value = q(math.prod(float(v.value) for v in inputs))  # type: ignore[union-attr,arg-type]
            first_page = min((v.page for v in inputs if v and v.page), default=None)
        else:
            value, first_page = None, None
        values.append(
            ExtractedValue(
                doc_id=extraction.doc_id,
                document_type=extraction.document_type,
                field=d.name,
                value=value,
                unit=d.unit,
                found=usable,
                page=first_page,
                origin=ValueOrigin.CALCULATED,
                formula=" x ".join(d.product_of),
                inputs=list(d.product_of),
            )
        )
    return extraction.model_copy(update={"values": values})
