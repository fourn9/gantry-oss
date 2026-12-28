"""Stable v1 surfaces. Membership and method guards remain authoritative."""


def commands(words):
    return frozenset(words.split())


COMMON = commands("identity describe_api")
ARTIFACTS = commands("restore_artifact list_artifact_files read_artifact_batch read_artifact_chunk capture_artifact")
INSPECTION = commands("""
    get_production_policy get_production_unit get_production_observation production_timeline
    find_production_units get_unit_investigation preview_unit_rework get_unit_action get_process_change
""")
ENGINEERING = COMMON | ARTIFACTS | INSPECTION | commands("""
    get_calculation_options record_calculation_comparison get_change_trace record_work_phase get_engineering_context search_engineering_knowledge get_development_state list_development_states get_design_assessment
    session_details project_details get_signal get_tool_revision get_tool_inputs get_validation_plan get_evidence_view
    query_evidence extract_json_evidence begin_change checkpoint_change share_change integrate_changes
    submit_change_review get_change_review list_change_reviews respond_to_change_review record_state_restore
    request_engineering_check get_engineering_work check_execution propose_unit_action request_unit_checks
    prepare_engineering_candidate request_saved_engineering_check get_engineering_check_result
    propose_process_change request_process_regression studio_comment studio_inbox studio_acknowledge
""")
# An embedded application never receives delegated execution or administrative
# credentials. Live equipment, application and Runner are separate principals.
APP = COMMON | commands("""
    submit_tool_revision get_tool_revision compose_tool_inputs get_tool_inputs project_events get_production_observation
    get_production_policy get_production_unit production_timeline find_production_units
""")
STATION = COMMON | commands("get_station_work list_station_requests record_production_event")
RUNNER = COMMON | ARTIFACTS | commands("""
    development_state check_execution start_execution record_execution_step finish_execution
    record_state_evaluation cancel_execution
""")
PLATFORM = APP | STATION | RUNNER | INSPECTION | commands("""
    workspace_members grant_workspace_member revoke_workspace_member save_project project_details
    configure_integration sync_integration ingest_signal upload_project_files get_signal
    create_product_session link_product_session configure_development select_development_state
    connect_development initialize_continuity advance_development
    get_development_state get_design_assessment list_development_states get_validation_plan
    record_evidence_view record_validation_map plan_validation observe_execution invalidate_submission
    configure_organization configure_bot configure_bot_runtime configure_bot_project bind_development_bot
    configure_automation configure_review_team configure_production confirm_unit_resolution
    record_process_rollout get_calculation_options record_calculation_comparison get_change_trace record_work_phase get_engineering_context retry_contract reuse_contract
""")
SURFACES = {'engineering': ENGINEERING, 'platform': PLATFORM}


def resolve_operation(path):
    """Return one exact operation name, never rewrite path components."""
    parts = path.split('/')
    if len(parts) != 4 or parts[:2] != ['', 'v1'] or not parts[3]:
        return None
    _, _, surface, operation = parts
    if surface == 'commands' or operation in SURFACES.get(surface, ()):
        return operation
    return None
