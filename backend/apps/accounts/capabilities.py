"""The permission catalogue and the default role matrix.

These seed the Permission and Role tables (see the `seed_roles` command). Later phases add
their own entries here, for example `documents.manage`.
"""

CAPABILITIES = {
    "dashboard.view": "Open the dashboard",
    "models.view": "See available models",
    "models.use": "Run prompts against active models",
    "models.manage": "Import, configure, clone, activate and deactivate models",
    "models.delete": "Delete models",
    "models.export": "Download model files",
    "users.manage": "Create and edit users and departments",
    "audit.view": "Read the audit log",
    "system.view": "See hardware usage and service health",
}

SUPER_ADMIN = "super_admin"
AI_ADMIN = "ai_admin"
DEPARTMENT_ADMIN = "department_admin"
USER = "user"

ROLES = {
    SUPER_ADMIN: ("Super Administrator", "Complete access, including users", list(CAPABILITIES)),
    AI_ADMIN: (
        "AI Administrator",
        "Manages models and watches system resources",
        [
            "dashboard.view",
            "models.view",
            "models.use",
            "models.manage",
            "models.delete",
            "models.export",
            "system.view",
        ],
    ),
    DEPARTMENT_ADMIN: (
        "Department Administrator",
        "Manages one department's documents and knowledge bases (from Phase 2)",
        ["dashboard.view", "models.view", "models.use"],
    ),
    USER: ("Normal User", "Uses active models", ["dashboard.view", "models.view", "models.use"]),
}
