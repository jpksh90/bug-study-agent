"""Structured outputs for every agent. Every label must carry quoted evidence."""
import os
from typing import Literal

import yaml
from pydantic import BaseModel, Field

CODEBOOK = yaml.safe_load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "codebook.yaml")))
CATEGORY_IDS = tuple(c["id"] for c in CODEBOOK["categories"])
Category = Literal[CATEGORY_IDS]  # type: ignore[valid-type]

Confidence = Literal["high", "medium", "low"]


class Evidence(BaseModel):
    quote: str = Field(description="Verbatim text copied from the issue, a comment, a diff or a source file.")
    source: str = Field(description="Where the quote came from, e.g. 'issue body', 'comment by X', 'PR #12 diff', 'src/lib.rs'.")


class Triage(BaseModel):
    verdict: Literal["free_threading_bug", "other_boundary_bug", "not_a_bug", "build_or_packaging", "unclear"]
    confidence: Confidence
    evidence: list[Evidence] = Field(min_length=1)


class Label(BaseModel):
    category: Category
    root_cause: str = Field(description="One or two sentences, in your own words.")
    fix_pattern: Literal["lock_added", "frozen_pyclass", "opt_out_gil_used_true", "strong_ref_api",
                         "removed_unsafe_impl", "redesign", "other", "unfixed"]
    confidence: Confidence
    evidence: list[Evidence] = Field(min_length=1)


class Verification(BaseModel):
    agrees: bool
    proposed_category: Category = Field(description="Your own category; equal to the given one if you agree.")
    argument: str = Field(description="The strongest argument against the given label, then your conclusion.")
    evidence: list[Evidence] = Field(min_length=1)
