"""Suppliers."""

from fastapi import APIRouter, HTTPException

from app.api.deps import APStaff, SessionDep
from app.engine.models import Vendor
from app.services import workspace

router = APIRouter(prefix="/vendors")


@router.get("", response_model=list[Vendor], summary="List suppliers")
def list_vendors(session: SessionDep, _: APStaff) -> list[Vendor]:
    return workspace.list_vendors(session)


@router.get("/{vendor_id}", response_model=Vendor, summary="Get one supplier")
def read_vendor(vendor_id: str, session: SessionDep, _: APStaff) -> Vendor:
    vendor = workspace.get_vendor(session, vendor_id)
    if vendor is None:
        raise HTTPException(404, f"Supplier {vendor_id} not found")
    return vendor
