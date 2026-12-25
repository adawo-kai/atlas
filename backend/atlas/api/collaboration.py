"""Comments."""
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import StringConstraints
from sqlalchemy import select

from ..access import WS, Ctx, load_workspace
from ..errors import AtlasError, not_found
from ..models import Comment, Dataset, DatasetVersion, Feature, Notification, Report, Scenario, User
from .common import Body, Limit, Offset, iso, page

router = APIRouter(prefix="/workspaces/{workspace_id}/comments", tags=["collaboration"])
Subject = Literal["workspace", "feature", "scenario", "report", "dataset"]
MODELS = {"scenario": Scenario, "report": Report, "dataset": Dataset}


class NewComment(Body):
    subject_type: Subject
    subject_id: uuid.UUID
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


def _title(ctx: Ctx, kind: str, subject_id: uuid.UUID) -> str:
    """Name of the commented object. Also proves that it belongs to this workspace."""
    if kind == "workspace":
        if subject_id != ctx.workspace.id:
            raise not_found("Workspace")
        return ctx.workspace.name
    if kind == "feature":
        f = ctx.db.scalar(select(Feature).join(DatasetVersion, DatasetVersion.id == Feature.version_id).join(Dataset, Dataset.id == DatasetVersion.dataset_id)
                          .where(Feature.id == subject_id, Dataset.workspace_id == ctx.workspace.id))
        if not f:
            raise not_found("Object")
        return f.name or f.category
    x = ctx.get(MODELS[kind], subject_id)
    return x.title if kind == "report" else x.name


@router.get("")
def comments(ctx: WS(), subject_type: Subject | None = None, subject_id: uuid.UUID | None = None, limit: Limit = 100, offset: Offset = 0):
    q = select(Comment, User.name).outerjoin(User, User.id == Comment.author_id).where(Comment.workspace_id == ctx.workspace.id).order_by(Comment.created_at.desc())
    if subject_type:
        q = q.where(Comment.subject_type == subject_type)
    if subject_id:
        q = q.where(Comment.subject_id == subject_id)
    return page(ctx.db, q, limit, offset, lambda r: {"id": str(r[0].id), "subject_type": r[0].subject_type, "subject_id": str(r[0].subject_id), "body": r[0].body, "author": r[1], "mine": r[0].author_id == ctx.user.id, "created_at": iso(r[0].created_at)})


@router.post("", status_code=201)
def add(body: NewComment, ctx: WS("comment")):
    title = _title(ctx, body.subject_type, body.subject_id)
    c = Comment(workspace_id=ctx.workspace.id, author_id=ctx.user.id, **body.model_dump())
    ctx.db.add(c)
    ctx.db.flush()
    ctx.audit("comment.added", None, on=body.subject_type, name=title)
    # Tell the people already in this discussion, if they can still open the workspace.
    for user in ctx.db.scalars(select(User).where(User.id.in_(select(Comment.author_id).where(Comment.subject_id == body.subject_id, Comment.workspace_id == ctx.workspace.id)), User.id != ctx.user.id)):
        try:
            load_workspace(ctx.db, user, ctx.workspace.id)
        except AtlasError:
            continue
        ctx.db.add(Notification(user_id=user.id, org_id=ctx.org.id, workspace_id=ctx.workspace.id, code="comment_added", data={"by": ctx.user.name, "name": title, "subject_type": body.subject_type, "subject_id": str(body.subject_id)}))
    return {"id": str(c.id), "subject_type": c.subject_type, "subject_id": str(c.subject_id), "body": c.body, "author": ctx.user.name, "mine": True, "created_at": iso(c.created_at)}


@router.delete("/{comment_id}", status_code=204)
def remove(comment_id: uuid.UUID, ctx: WS("view")):
    c = ctx.get(Comment, comment_id)
    if c.author_id != ctx.user.id:
        ctx.need("workspace.manage")
    ctx.db.delete(c)
