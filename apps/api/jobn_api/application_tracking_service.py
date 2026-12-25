"""MISSION-16 application tracking service. Local HITL only; never sends email."""

from .application_tracking_models import (
    ApplicationFollowUp,
    ApplicationNote,
    ApplicationStageEvent,
    ApplicationTrackingOverview,
    ApplicationTrackingSnapshot,
    CreateFollowUpRequest,
    CreateNoteRequest,
    CreateStageEventRequest,
    FollowUpDueFilter,
    FollowUpStatus,
    PipelineStage,
    SetPipelineStageRequest,
    UpdateFollowUpRequest,
    UpdateNoteRequest,
    UpdateStageEventRequest,
)
from .application_tracking_repository import ApplicationTrackingRepository
from .storage import EncryptedStorage


class ApplicationTrackingService:
    def __init__(self, storage: EncryptedStorage):
        self.storage = storage
        self.repository = ApplicationTrackingRepository(storage)

    def get_overview(
        self,
        profile_id: str,
        *,
        pipeline_stage: str | PipelineStage | None = None,
        follow_up: str | FollowUpDueFilter | None = None,
    ) -> ApplicationTrackingOverview:
        return self.repository.get_overview(
            profile_id, pipeline_stage=pipeline_stage, follow_up=follow_up
        )

    def get_tracking(self, application_id: str) -> ApplicationTrackingSnapshot:
        return self.repository.get_tracking(application_id)

    def set_pipeline_stage(
        self, application_id: str, request: SetPipelineStageRequest
    ) -> ApplicationTrackingSnapshot:
        return self.repository.set_pipeline_stage(application_id, request)

    def list_stage_events(self, application_id: str) -> list[ApplicationStageEvent]:
        return self.repository.list_stage_events(application_id)

    def create_stage_event(
        self, application_id: str, request: CreateStageEventRequest
    ) -> ApplicationStageEvent:
        return self.repository.create_stage_event(application_id, request)

    def update_stage_event(
        self,
        application_id: str,
        event_id: str,
        request: UpdateStageEventRequest,
    ) -> ApplicationStageEvent:
        return self.repository.update_stage_event(application_id, event_id, request)

    def list_follow_ups(
        self,
        application_id: str,
        *,
        due: str | FollowUpDueFilter | None = None,
        status: str | FollowUpStatus | None = None,
    ) -> list[ApplicationFollowUp]:
        return self.repository.list_follow_ups(application_id, due=due, status=status)

    def create_follow_up(
        self, application_id: str, request: CreateFollowUpRequest
    ) -> ApplicationFollowUp:
        return self.repository.create_follow_up(application_id, request)

    def update_follow_up(
        self,
        application_id: str,
        follow_up_id: str,
        request: UpdateFollowUpRequest,
    ) -> ApplicationFollowUp:
        return self.repository.update_follow_up(application_id, follow_up_id, request)

    def list_notes(self, application_id: str) -> list[ApplicationNote]:
        return self.repository.list_notes(application_id)

    def create_note(self, application_id: str, request: CreateNoteRequest) -> ApplicationNote:
        return self.repository.create_note(application_id, request)

    def update_note(
        self, application_id: str, note_id: str, request: UpdateNoteRequest
    ) -> ApplicationNote:
        return self.repository.update_note(application_id, note_id, request)

    def delete_note(self, application_id: str, note_id: str) -> None:
        self.repository.delete_note(application_id, note_id)
