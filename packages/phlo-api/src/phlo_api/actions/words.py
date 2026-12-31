"""What each action is called where people decide about it, and what sets it apart.

Every route that changes something is in :data:`CHANGES`, and everything that an agent
cannot have is in :data:`NOT_OFFERED` with the reason. A test fails when a route or a job
of the lakehouse's computer is in neither, so nothing new is left out by accident.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class About:
    """What the route itself does not say about an action."""

    # As a person reads it on a card, and on the button: a verb first.
    title: str
    # Deletes, stops or replaces something, so a plan stops before it.
    ends: bool = False
    # Always waits for a person, whatever the project says.
    always_asks: bool = False
    # It answers with a password or a token, which only the person who approves it sees.
    gives_secret: bool = False
    # A review of someone's work. A person who approved all actions ahead did not review it.
    reviews: bool = False


#: Routes that change something, by operation.
CHANGES: dict[str, About] = {
    # Who may do what, packages and settings
    "v1_admin_access_change": About("Change who may do what", always_asks=True),
    "v1_admin_service_account_create": About(
        "Make an account for a program", always_asks=True, gives_secret=True
    ),
    "v1_admin_service_account_revoke": About(
        "Stop a program's account", ends=True, always_asks=True
    ),
    "v1_admin_settings_put": About("Change the governance settings", always_asks=True),
    "v1_agent_levels_put": About("Change what agents may do", always_asks=True),
    "v1_personal_data_look": About("Look for personal data"),
    # Tables and runs
    "v1_asset_audit_proposal": About("Propose a quality check"),
    "v1_asset_audit_proposal_pull_request": About(
        "Open a pull request for a check", always_asks=True
    ),
    "v1_asset_audit_proposal_save": About("Save a quality check"),
    "v1_asset_backfill": About("Load past partitions"),
    "v1_asset_run": About("Build a table"),
    "v1_dropped_table_restore": About("Bring back a dropped table"),
    "v1_job_launch": About("Start a job"),
    "v1_job_describe": About("Name a job, or say what it does"),
    "v1_activity_retry": About("Try failed runs again"),
    "v1_run_cancel": About("Stop a run", ends=True),
    "v1_backfill_cancel": About("Stop a load of many days", ends=True),
    "v1_run_retry": About("Run it again"),
    "v1_schedule_action": About("Turn a schedule on or off"),
    "v1_table_rollback": About(
        "Put a table back to an earlier version", ends=True, always_asks=True
    ),
    "v1_table_list_create": About("Keep a list of tables"),
    "v1_table_list_update": About("Change a list of tables"),
    "v1_table_list_delete": About("Forget a list of tables", ends=True),
    "v1_post_continuity_apply": About("Carry out planned table maintenance", ends=True),
    # Files that become tables
    "v1_csv_candidate_load": About("Load a CSV file into a branch"),
    "v1_csv_candidate_plan": About("Plan the load of a CSV file"),
    "v1_csv_candidate_reconcile": About("Read the result of a CSV load again"),
    "v1_csv_destination": About("Choose the table for a CSV file"),
    "v1_csv_upload": About("Upload a CSV file"),
    "v1_csv_upload_archive": About("Put a CSV file away, or bring it back"),
    "v1_csv_upload_reclaim": About("Delete a CSV file's contents", ends=True),
    "v1_csv_upload_review": About("Correct a CSV file's columns"),
    "v1_file_table_checks": About("Set what must be true of a file's table"),
    "v1_file_table_create": About("Make a table from a file"),
    "v1_file_table_expectation": About("Set how often a file is due"),
    "v1_file_table_file": About("Add a file to a table"),
    "v1_file_table_load": About("Load a table from its files"),
    "v1_file_table_practice": About("Add the sample's next file"),
    "v1_file_table_schedule": About("Set when files are looked for"),
    "v1_file_table_set_aside": About("Leave rows out until they are corrected"),
    "v1_workbook_layout_create": About("Load workbooks of a new layout"),
    "v1_workbook_layout_save": About("Change where the values are in workbooks"),
    "v1_workbook_layout_undo": About("Take back the tables of workbooks", ends=True),
    "v1_workbook_add": About("Add a workbook"),
    "v1_workbook_load": About("Load the tables of workbooks"),
    "v1_workbook_set_aside": About("Move a workbook out of its folder"),
    "v1_workbooks_leave_out": About("Load without the workbooks that do not fit"),
    "v1_file_table_undo": About("Take back a table made from files", ends=True),
    "v1_sample_orders": About("Upload the sample orders"),
    "v1_create_pipeline": About("Write a new pipeline"),
    # Branches and production
    "v1_branch_checks": About("Check a branch"),
    "v1_branch_create": About("Make a branch"),
    "v1_branch_delete": About("Delete a branch", ends=True),
    "v1_branch_merge": About("Merge a branch", ends=True, always_asks=True),
    "v1_branch_merge_decide": About("Choose whose columns a merge takes"),
    "v1_branch_rebase": About("Bring a branch up to date"),
    "v1_staging_checks": About("Check what is in staging"),
    "v1_staging_promote": About("Put staging live", ends=True, always_asks=True),
    "v1_staging_resync": About("Reset staging to production", ends=True),
    "v1_wap_approval": About(
        "Approve or reject held data", ends=True, always_asks=True, reviews=True
    ),
    # Models, metrics, words
    "v1_change_ask": About("Ask for a review"),
    "v1_change_comment": About("Comment on a change"),
    "v1_change_create": About("Change a model"),
    "v1_change_edit": About("Edit a change"),
    "v1_change_leave_out": About("Leave a model out of a change"),
    "v1_change_left_out_delete": About("Delete what a change left out", ends=True),
    "v1_change_live": About("Put a change live", ends=True),
    "v1_change_new_model": About("Make a new model"),
    "v1_change_review": About("Review a change", ends=True, always_asks=True, reviews=True),
    "v1_change_take_back": About("Put a model back in a change"),
    "v1_change_throw_away": About("Throw a change away", ends=True),
    "v1_change_try": About("Try a change on a copy"),
    "v1_change_try_delete": About("Delete a try's copy", ends=True),
    "v1_change_undo": About("Undo a change", ends=True),
    "v1_data_product_archive": About("Put a data product away"),
    "v1_data_product_create": About("Make a data product"),
    "v1_data_product_publish": About("Publish a data product", always_asks=True, reviews=True),
    "v1_data_product_reclaim": About("Delete a data product", ends=True),
    "v1_data_product_restore": About("Bring back a data product"),
    "v1_data_product_update": About("Change a data product"),
    "v1_descriptions_save": About(
        "Describe a table, or say who owns it, its domain or when it is late"
    ),
    "v1_turned_off_save": About("Turn assets or a job off, or on again", ends=True),
    "v1_metric_model_archive": About("Put a metric away"),
    "v1_metric_model_create": About("Make a metric"),
    "v1_metric_model_reclaim": About("Delete a metric", ends=True),
    "v1_metric_model_restore": About("Bring back a metric"),
    "v1_metric_model_update": About("Change a metric"),
    "v1_semantic_descriptions_save": About("Describe metrics and semantic models"),
    "v1_semantic_metrics_add": About("Add metrics to a table"),
    "v1_home_graphs_save": About("Choose the graphs on Home"),
    "v1_catalog_patch_asset": About("Change an asset in the catalogue"),
    "v1_catalog_proxy_post": About("Add something to the catalogue"),
    "v1_catalog_proxy_patch": About("Change something in the catalogue"),
    "v1_catalog_proxy_delete": About("Delete something from the catalogue", ends=True),
    # Problems and notifications
    "v1_problem_report": About("Report a problem with a table"),
    "v1_problem_take": About("Take a problem on, or hand it over"),
    "v1_problem_let_go": About("Let go of a problem"),
    "v1_problem_watch": About("Hear when a problem is over, or stop hearing"),
    "v1_problem_finding": About("Say what a problem is"),
    "v1_problem_note": About("Write a note on a problem"),
    "v1_problem_note_delete": About("Take out a note"),
    "v1_problem_check": About("Run a failing check again"),
    "v1_problem_issue_create": About(
        "Make an issue about a problem",
        always_asks=True,
    ),
    "v1_issue_create": About(
        "Ask for something new in an issue",
        always_asks=True,
    ),
    "v1_problem_pause": About("Pause what is built from a problem's tables"),
    "v1_problem_start": About("Start again what a problem paused"),
    "v1_problem_solve": About("Say that a problem is solved", always_asks=True),
    "v1_problem_reopen": About("Say that a problem is not solved"),
    "v1_notifications_read": About("Mark notifications as read"),
    # Queries and notebooks
    "v1_query_submit": About("Run SQL that changes something", ends=True),
    "v1_query_cancel": About("Stop a query", ends=True),
    "v1_saved_query_create": About("Save a query"),
    "v1_saved_query_update": About("Change a saved query"),
    "v1_saved_query_delete": About("Delete a saved query", ends=True),
    "v1_notebook_save": About("Save a notebook"),
    "v1_notebook_delete": About("Delete a notebook", ends=True),
    "v1_notebook_move": About("Rename a notebook"),
    "v1_notebook_git_commit": About("Commit notebooks to Git"),
    "v1_notebook_schedule": About("Schedule a notebook", always_asks=True),
    "v1_notebook_run_start": About("Run a notebook", always_asks=True),
    "v1_notebook_kernel_start": About("Start a notebook's kernel"),
    "v1_notebook_kernel_stop": About("Stop a notebook's kernel", ends=True),
    "v1_notebook_kernel_interrupt": About("Stop a notebook's cell", ends=True),
    "v1_notebook_kernel_restart": About("Restart a notebook's kernel", ends=True),
    # Python of an agent, on the lakehouse's computer.
    "v1_notebook_kernel_run": About("Run a notebook's cell", always_asks=True),
    "v1_report_save": About("Save a report"),
    "v1_report_build": About("Build a report"),
    "v1_report_delete": About("Delete a report", ends=True),
    # The lakehouse's computer
    "v1_host_helper_start": About("Start phlo's helper", always_asks=True),
    "v1_host_job_stop": About("Stop what the lakehouse's computer is doing", ends=True),
}

#: Routes that take a body and still change nothing, so nobody has to approve them.
ONLY_LOOKS: frozenset[str] = frozenset(
    {
        "v1_asset_audit_proposal_test",
        "v1_asset_exact_row_count",
        "v1_branch_trial_merge",
        "v1_home_graph_try",
        "v1_lint_project",
        "v1_metric_model_preview",
        "v1_notebook_kernel_complete",
        "v1_post_continuity_plan",
        "v1_query_explain",
        "v1_query_rows",
        "v1_report_preview",
        "v1_report_starter",
        "v1_semantic_compile",
        "v1_semantic_query",
        "v1_validate_schema",
        "v1_validate_pipeline",
        "v1_workbook_look",
    }
)

#: Jobs of the lakehouse's computer that end or replace something.
KINDS_THAT_END: frozenset[str] = frozenset(
    {
        "alerts.address.off",
        "alerts.observatory.off",
        "alerts.off",
        "assistant.off",
        "backups.remote.off",
        "backups.restore",
        "backups.schedule.off",
        "backups.table",
        "moves.go",
        "moves.undo",
        "secrets.remove",
        "secrets.swap",
        "secrets.swap.undo",
        "services.restart",
        "services.stop",
        "storage.clear",
        "retention.run",
        "storage.tidy",
        "storage.tidy.all",
        "storage.use.here",
        "storage.use.catalogue",
        "storage.use.catalogue.back",
        "storage.use.r2",
        "storage.use.s3",
        "tools.remove",
        "upgrades.apply",
        "upgrades.packages",
        "upgrades.rollback",
    }
)

#: Jobs that change who can get in, or what may be done from a page.
KINDS_THAT_ALWAYS_ASK: frozenset[str] = frozenset(
    {
        "secrets.encrypt",
        "secrets.remove",
        "secrets.set",
        "secrets.swap",
        "secrets.swap.undo",
        "settings.set",
        "sign_in.apply",
        "terminal.on",
    }
)

#: Jobs that only show something, though the computer runs a command for it.
KINDS_THAT_SHOW: frozenset[str] = frozenset(
    {
        "backups.check",
        "changes.show",
        "runs.debug",
        "runs.diff",
        "runs.log",
        "runs.why",
        "secrets.vaults",
        "services.ports",
        "sign_in.plan",
        "packages.search",
        "tries.show",
        "upgrades.check",
        "upgrades.plan",
    }
)

#: The action of each job that has a route, or a way of its own.
OWN_WAY: dict[str, str] = {
    "access.change": "admin_access_change",
    "agents.set": "agent_levels_put",
    "changes.live": "change_live",
    "changes.try": "change_try",
    "changes.undo": "change_undo",
    "commands.run": "command_run",
    "files.write": "project_file_write",
    "tries.discard": "change_try_delete",
}

_ITS_JOBS = "Each job of the lakehouse's computer is an action of its own."
_OWN_DECISION = "Only a person decides about what an agent asked for."
_TERMINAL = "A terminal is for a person at a keyboard. `command_run` runs one command."
_ENDLESS = "It never ends. `run_logs` and `runs` say the same when they are asked."
_CHAT = "The chat is an agent itself, and its offers are for the person who asked it."
_PASSWORD = "It shows a password, which stays between phlo and the person."

_INSTALLS = "`tools.add` and `packages.add` do it, and restart what has to read the new package."
_PAGE = "It is a page for a person. `report_words` says what is in it."

#: What an agent cannot have, and why.
NOT_OFFERED: dict[str, str] = {
    "v1_signature_create": "A signature is a person's own. They give it when they approve.",
    "v1_me_role": "The role someone works in is theirs to choose.",
    "v1_trino_query_completed": "Only Trino calls this.",
    "v1_host_job_ask": _ITS_JOBS,
    "v1_host_look": _ITS_JOBS,
    "v1_package_install": _INSTALLS,
    "v1_package_install_plan": _INSTALLS,
    "v1_events": _ENDLESS,
    "v1_report_page": _PAGE,
    "v1_report_pdf": _PAGE,
    "v1_stream_run_logs": _ENDLESS,
    "v1_workbook_editor": "It is a part of a page.",
    "v1_workbook_content": "It is a file for Excel. `workbook_file` says what is in it.",
    "v1_extension_asset": "It is a part of a page.",
    "v1_terminals": _TERMINAL,
    "v1_terminal_open": _TERMINAL,
    "v1_terminal_close": _TERMINAL,
    "v1_terminal_input": _TERMINAL,
    "v1_terminal_output": _TERMINAL,
    "v1_assistant_ask": _CHAT,
    "v1_assistant_answer": _CHAT,
    "v1_assistant_chat": _CHAT,
    "v1_assistant_chat_delete": _CHAT,
    "v1_assistant_chats": _CHAT,
    "v1_assistant_offer_do": _CHAT,
    "v1_assistant_offer_dismiss": _CHAT,
    "v1_assistant_stop": _CHAT,
    "v1_assistant_suggestions": _CHAT,
    "v1_assistant_settle": _CHAT,
    "v1_assistant_test": _CHAT,
    "v1_actions": "It is this list.",
    "v1_action": "It is this list.",
    "v1_action_look": "It is how an agent uses this list.",
    "v1_action_requests": _OWN_DECISION,
    "v1_action_request": _OWN_DECISION,
    "v1_action_request_create": _OWN_DECISION,
    "v1_action_request_decide": _OWN_DECISION,
    "v1_action_request_undo": _OWN_DECISION,
    "secrets.show": _PASSWORD,
    "connect.show": _PASSWORD,
}

#: Where an action belongs, by the first tag of its route.
AREAS: dict[str, str] = {
    "authoring": "Files and sources",
    "continuity": "Tables",
    "logs": "Runs",
    "maintenance": "Tables",
    "observability": "Services",
    "v1 CSV loads to a private copy": "Files and sources",
    "v1 CSV uploads": "Files and sources",
    "v1 WAP": "Branches",
    "v1 activity": "Runs",
    "v1 admin audit": "Access",
    "v1 admin identity": "Access",
    "v1 agents": "Access",
    "observatory": "Runs",
    "v1 asset insights": "Tables",
    "v1 assets": "Tables",
    "v1 assistant": "Settings",
    "v1 authoring": "Files and sources",
    "v1 branches": "Branches",
    "v1 catalogue": "Catalog",
    "v1 changes": "Models",
    "v1 connect": "Access",
    "v1 data products": "Catalog",
    "v1 descriptions": "Catalog",
    "v1 dropped tables": "Tables",
    "v1 file tables": "Files and sources",
    "v1 host jobs": "This computer",
    "v1 issues": "Problems",
    "v1 problems": "Problems",
    "v1 jobs and runs": "Runs",
    "v1 load observations": "Runs",
    "v1 metrics": "Metrics",
    "v1 notebooks": "Notebooks",
    "v1 notifications": "Problems",
    "v1 operations": "Runs",
    "v1 packages": "Services",
    "v1 personal data": "Access",
    "v1 project files": "Files and sources",
    "v1 query workspace": "Queries",
    "v1 readiness": "Services",
    "v1 reports": "Reports",
    "v1 search": "Tables",
    "v1 semantic layer": "Metrics",
    "v1 staging": "Branches",
    "v1 tables": "Tables",
    "v1 upkeep": "Settings",
    "v1 workbooks": "Files and sources",
}

#: The same for jobs of the lakehouse's computer, by what comes before the first dot.
KIND_AREAS: dict[str, str] = {
    "alerts": "Settings",
    "assistant": "Settings",
    "backups": "Backups",
    "changes": "Models",
    "exports": "Files and sources",
    "models": "Models",
    "moves": "Storage",
    "packages": "Services",
    "retention": "Tables",
    "runs": "Runs",
    "secrets": "Access",
    "services": "Services",
    "settings": "Settings",
    "sign_in": "Access",
    "sources": "Files and sources",
    "storage": "Storage",
    "terminal": "This computer",
    "tools": "Services",
    "tries": "Models",
    "upgrades": "Services",
    "upkeep": "Settings",
}

#: Everything else, such as what the platform says about itself.
ELSEWHERE = "The lakehouse"
