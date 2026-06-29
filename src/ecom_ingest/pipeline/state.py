"""LangGraph state schema — the source of truth for pipeline keys."""

from typing import Optional, TypedDict


class IngestionState(TypedDict):
    raw_img_path: str
    merchant_notes: str
    cropped_img_path: Optional[str]
    spatial_bbox: Optional[dict]
    vision_attributes: Optional[dict]
    pricing_recommendation: Optional[float]
    similar_catalog_items: Optional[list]
    compliance_validation: Optional[dict]
    seo_optimized_listing: Optional[dict]
    api_usage: Optional[dict]
    rejection_reason: Optional[str]
