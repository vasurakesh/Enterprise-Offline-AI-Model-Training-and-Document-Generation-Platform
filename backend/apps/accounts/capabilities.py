"""The permission catalogue and the default role matrix.

These seed the Permission and Role tables (see the `bootstrap` command). Later phases add
their own entries here.
"""

CAPABILITIES = {
    "dashboard.view": "Open the dashboard",
    "models.view": "See available models",
    "models.use": "Run prompts against active models",
    "models.manage": "Import, configure, clone, activate and deactivate models",
    "models.delete": "Delete models",
    "models.export": "Download model files",
    "documents.view": "Open documents shared with you",
    "documents.upload": "Upload documents",
    "documents.manage": "Manage the documents of your own department",
    "documents.manage_all": "Manage documents, categories and knowledge bases of every department",
    "knowledge.view": "Open knowledge bases shared with you",
    "knowledge.manage": "Manage the knowledge bases of your own department",
    "styles.view": "Write with approved writing styles and terms",
    "styles.manage": "Manage the writing styles and terms of your own department",
    "users.manage": "Create and edit users and departments",
    "audit.view": "Read the audit log",
    "system.view": "See hardware usage and service health",
}

_EVERYONE = [
    "dashboard.view",
    "models.view",
    "models.use",
    "documents.view",
    "documents.upload",
    "knowledge.view",
    "styles.view",
]

SUPER_ADMIN = "super_admin"
AI_ADMIN = "ai_admin"
DEPARTMENT_ADMIN = "department_admin"
USER = "user"

ROLES = {
    SUPER_ADMIN: ("Super Administrator", "Complete access, including users", list(CAPABILITIES)),
    AI_ADMIN: (
        "AI Administrator",
        "Manages models, documents, knowledge bases and writing styles, and watches system resources",
        [
            *_EVERYONE,
            "models.manage",
            "models.delete",
            "models.export",
            "documents.manage",
            "documents.manage_all",
            "knowledge.manage",
            "styles.manage",
            "system.view",
        ],
    ),
    DEPARTMENT_ADMIN: (
        "Department Administrator",
        "Manages one department's documents, knowledge bases and writing styles",
        [*_EVERYONE, "documents.manage", "knowledge.manage", "styles.manage"],
    ),
    USER: ("Normal User", "Uses active models and shared documents", _EVERYONE),
}
