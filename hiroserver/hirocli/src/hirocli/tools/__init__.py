"""Tool registry — lazily loaded.

Importing this package (``hirocli.tools``) must stay cheap so that the CLI's
fast paths (``hiro start``, ``hiro stop``, ``hiro status``…) don't pay the
~12-second cost of pulling in the knowledge stack (langchain_text_splitters →
sentence_transformers → torch + transformers + sklearn).

Two mechanisms make that work:

1. PEP 562 ``__getattr__`` — ``from hirocli.tools import KnowledgeIngestTool``
   only imports ``hirocli.tools.knowledge`` (not every tool module).
2. ``all_tools()`` imports happen inside the function body, so listing the
   registry is the only thing that triggers the full load.

Callers should still prefer importing from the specific submodule
(``from hirocli.tools.server import StartTool``) when they only need one tool —
that keeps the import graph minimal and self-documenting.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .base import Tool

# Map exported symbol -> submodule it lives in. Keep in sync with the tool
# modules under hirocli/tools/. Static type-checkers see the names via the
# TYPE_CHECKING block below; runtime resolution goes through __getattr__.
_LAZY_EXPORTS: dict[str, str] = {
    # conversation
    "ConversationChannelClearMessagesTool": ".conversation",
    "ConversationChannelCreateTool": ".conversation",
    "ConversationChannelDeleteTool": ".conversation",
    "ConversationChannelGetTool": ".conversation",
    "ConversationChannelListTool": ".conversation",
    "ConversationChannelUpdateTool": ".conversation",
    "MessageHistoryTool": ".conversation",
    "MessageReactTool": ".conversation",
    "MessageSendTool": ".conversation",
    # logs
    "LogProblemsTool": ".logs",
    "LogSearchTool": ".logs",
    "LogStoryTool": ".logs",
    "LogStoriesTool": ".logs",
    "LogTailTool": ".logs",
    # llm catalog
    "LlmCatalogGetModelTool": ".llm_catalog",
    "LlmCatalogListModelsTool": ".llm_catalog",
    "LlmCatalogListProvidersTool": ".llm_catalog",
    # provider
    "AvailableModelsListTool": ".provider",
    "ProviderAddApiKeyTool": ".provider",
    "ProviderListConfiguredTool": ".provider",
    "ProviderRemoveTool": ".provider",
    "ProviderSetEndpointTool": ".provider",
    "ProviderCheckEndpointTool": ".provider",
    "ProviderCheckKeyTool": ".provider",
    "ProviderEnvKeysTool": ".provider",
    "ProviderEnvKeysAddTool": ".provider",
    # character
    "CharacterCreateTool": ".character",
    "CharacterDeleteTool": ".character",
    "CharacterGetTool": ".character",
    "CharacterListTool": ".character",
    "CharacterUpdateTool": ".character",
    "CharacterUploadPhotoTool": ".character",
    # channel
    "ChannelConfigSetTool": ".channel",
    "ChannelConfigShowTool": ".channel",
    "ChannelDisableTool": ".channel",
    "ChannelEnableTool": ".channel",
    "ChannelInstallTool": ".channel",
    "ChannelListTool": ".channel",
    "ChannelRemoveTool": ".channel",
    "ChannelSetupTool": ".channel",
    # device
    "DeviceAddTool": ".device",
    "DeviceAssignTool": ".device",
    "DeviceListTool": ".device",
    "DeviceRevokeTool": ".device",
    # extension
    # AI profiles and uses (Phase 7a)
    "AiProfilesListTool": ".ai",
    "AiProfileRestoreDefaultTool": ".ai",
    "AiTryTool": ".ai",
    "AiUsageTool": ".ai",
    "AiUsageImportHomeHiroTool": ".ai",
    # Voices (Phase 7b)
    "VoiceAddTool": ".voice",
    "VoiceCatalogTool": ".voice",
    "VoiceClipAddTool": ".voice",
    "VoiceClipCacheTool": ".voice",
    "VoiceClipDeleteTool": ".voice",
    "VoiceDeleteTool": ".voice",
    "VoiceDesignTool": ".voice",
    "VoiceProfilesListTool": ".voice",
    "VoiceTryTool": ".voice",
    "VoiceUsesListTool": ".voice",
    "VoiceUsesSetTool": ".voice",
    "VoiceVoicesTool": ".voice",
    "VoiceSoundsTool": ".voice",
    "VoiceImportHomeHiroTool": ".voice",
    "AiUsesForgetTool": ".ai",
    # preferences (the running core, their one writer)
    "PreferencesUpdateTool": ".preferences",
    "AiUsesListTool": ".ai",
    "AiUsesRefreshTool": ".ai",
    "AiUsesSetTool": ".ai",
    "LocalServerCheckTool": ".ai",
    "LocalServerSetTool": ".ai",
    "AiImportHomeHiroTool": ".ai",
    # plan tools (Phase 7a Part B)
    "PlanSignInTool": ".ai_plans",
    "PlanSignOutTool": ".ai_plans",
    "PlanStatusTool": ".ai_plans",
    "PlanTestTool": ".ai_plans",
    "PlanUpdateTool": ".ai_plans",
    "ExtensionAddTool": ".extension",
    "ExtensionAddressTool": ".extension",
    "ExtensionNamesTool": ".extension",
    "ExtensionListTool": ".extension",
    "ExtensionRemoveTool": ".extension",
    "ExtensionApprovalTool": ".extension",
    "ExtensionApproveTool": ".extension",
    "ExtensionPairAgainTool": ".extension",
    "ExtensionSignInTool": ".extension",
    "ExtensionStateTool": ".extension_state",
    # an app installed, started, stopped and removed by the core (Installing apps, phase 5)
    "ExtensionInstallSheetTool": ".extension_install",
    "ExtensionInstallPrepareTool": ".extension_install",
    "ExtensionInstallCancelTool": ".extension_install",
    "ExtensionInstallFinishTool": ".extension_install",
    "ExtensionInstallsTool": ".extension_install",
    "ExtensionStartTool": ".extension_install",
    "ExtensionStopTool": ".extension_install",
    "ExtensionInstallForgetTool": ".extension_install",
    "ExtensionUpgradeTool": ".extension_install",
    "ExtensionChannelInstallTool": ".extension_install",
    "ExtensionChannelUpgradeTool": ".extension_install",
    "ExtensionChannelRemoveTool": ".extension_install",
    # every name the machine serves (Installing apps, phase 4)
    "SitesAddTool": ".sites",
    "SitesListTool": ".sites",
    "SitesRemoveTool": ".sites",
    # https on those names (Https for the house names)
    "HttpsCertificateTool": ".https",
    "HttpsRemoveTool": ".https",
    "HttpsSetTool": ".https",
    "HttpsStatusTool": ".https",
    # notify (Phase 5)
    "NotifyTool": ".notify",
    # reminders (Hiro Row 1 - Mind A)
    "ReminderKeepTool": ".reminders",
    "ReminderFindTool": ".reminders",
    "ReminderListTool": ".reminders",
    "ReminderMarkTool": ".reminders",
    "ReminderEditTool": ".reminders",
    # skills (Hiro Row 1 - Mind B)
    "SkillReadTool": ".skills",
    "SkillLeaveTool": ".skills",
    "LookUpTool": ".look_up",
    # the web (Hiro Harness)
    "WebSearchTool": ".web",
    "WebOpenTool": ".web",
    # the Events page's reads (Hiro Row 1 - Mind A)
    "MindEventsTool": ".mind_events",
    "MindHeldTool": ".mind_events",
    "MindLooksTool": ".mind_events",
    "MindWakesTool": ".mind_events",
    "MindExtractionRunsTool": ".mind_events",
    "MindNoteTool": ".mind_events",
    "PersonMemoryPeopleTool": ".person_memory",
    "PersonMemoryListTool": ".person_memory",
    "PersonMemoryCorrectTool": ".person_memory",
    "PersonMemoryRemoveTool": ".person_memory",
    "PersonMemorySkillsTool": ".person_memory",
    # the Background work page (Ground B phase 10)
    "JobsTool": ".jobs",
    "JobRunAgainTool": ".jobs",
    "JobClearTool": ".jobs",
    # people (Phase 6)
    "OwnerSignInTool": ".people",
    "PeopleListTool": ".people",
    "PersonAddTool": ".people",
    "PersonPhotoRemoveTool": ".people",
    "PersonPhotoTool": ".people",
    "PersonRemoveTool": ".people",
    "PersonSignInRemoveTool": ".people",
    "PersonSignInTool": ".people",
    "PersonUpdateTool": ".people",
    "AccessListTool": ".people",
    "RoleAdminViewTool": ".people",
    "RoleAddTool": ".people",
    "RoleAdminTool": ".people",
    "RoleRemoveTool": ".people",
    "RoleRenameTool": ".people",
    "RoleRightsTool": ".people",
    "RoleSaysTool": ".people",
    # files
    "FilesHeadTool": ".files",
    # gateway
    "GatewaySetupTool": ".gateway",
    "GatewayStartTool": ".gateway",
    "GatewayStatusTool": ".gateway",
    "GatewayStopTool": ".gateway",
    "GatewayTeardownTool": ".gateway",
    # media
    "DescribeImageTool": ".media",
    "TranscribeTool": ".media",
    # image generation
    "GenerateImageTool": ".image_gen",
    # memory
    "MemoryClearTool": ".memory",
    "MemoryListTool": ".memory",
    # knowledge (heavy: pulls torch + transformers; do NOT touch on fast paths)
    "KnowledgeAnswerTool": ".knowledge",
    "KnowledgeCreateCategoryTool": ".knowledge",
    "KnowledgeCreateTagTool": ".knowledge",
    "KnowledgeDeleteDocumentTool": ".knowledge",
    "KnowledgeGetDocumentTool": ".knowledge",
    "KnowledgeIngestTool": ".knowledge",
    "KnowledgeJobStatusTool": ".knowledge",
    "KnowledgeListCategoriesTool": ".knowledge",
    "KnowledgeListDocumentsTool": ".knowledge",
    "KnowledgeListTagsTool": ".knowledge",
    "KnowledgeScanFolderTool": ".knowledge",
    "KnowledgeSearchTool": ".knowledge",
    "KnowledgeReingestDocumentTool": ".knowledge",
    "KnowledgeUpdateDocumentMetadataTool": ".knowledge",
    # knowledge_graph
    "KnowledgeGraphExportTool": ".knowledge_graph",
    "KnowledgeGraphIngestBatchTool": ".knowledge_graph",
    "KnowledgeGraphIngestTool": ".knowledge_graph",
    # server
    "RestartTool": ".server",
    "SetupTool": ".server",
    "StartTool": ".server",
    "StatusTool": ".server",
    "StopTool": ".server",
    "TeardownTool": ".server",
    "UninstallTool": ".server",
    "UpgradeTool": ".server",
    # setup items (Onboarding, phase 3)
    "SetupFillTool": ".setup_items",
    "SetupFoundTool": ".setup_items",
    "SetupLinkTool": ".setup_items",
    "SetupListTool": ".setup_items",
    "SetupModelsSaveTool": ".setup_items",
    "SetupWhatsNewTool": ".setup_items",
    "SetupWhatsNewSeenTool": ".setup_items",
    "SetupModelsTool": ".setup_items",
    "SetupProvidersTool": ".setup_items",
    # service (Linux systemd; CLI-only)
    "InstallStepsTool": ".service",
    "ServiceInstallTool": ".service",
    "ServiceStartTool": ".service",
    "ServiceStatusTool": ".service",
    "ServiceStopTool": ".service",
    "ServiceUninstallTool": ".service",
    # policy
    "PolicyGetTool": ".policy",
    # workspace
    "WorkspaceCreateTool": ".workspace",
    "WorkspaceListTool": ".workspace",
    "WorkspaceRemoveTool": ".workspace",
    "WorkspaceShowTool": ".workspace",
    "WorkspaceUpdateTool": ".workspace",
}


def __getattr__(name: str):
    """PEP 562 lazy loader for ``from hirocli.tools import X``.

    Only the submodule containing ``X`` is imported, so callers that ask for a
    cheap tool don't drag in the knowledge / agent-graph stack.
    """
    module_path = _LAZY_EXPORTS.get(name)
    if module_path is None:
        raise AttributeError(f"module 'hirocli.tools' has no attribute {name!r}")
    import importlib

    module = importlib.import_module(module_path, __name__)
    value = getattr(module, name)
    globals()[name] = value  # cache for subsequent accesses
    return value


def __dir__() -> list[str]:
    return sorted({"Tool", "all_tools", *_LAZY_EXPORTS.keys()})


def all_tools() -> list[Tool]:
    """Return one fresh instance of every registered tool.

    Imports happen inside the function so listing the registry is the only
    code path that pays the full transitive import cost.
    """
    from .preferences import PreferencesUpdateTool
    from .ai import (
        AiProfileRestoreDefaultTool,
        AiProfilesListTool,
        AiTryTool,
        AiUsageTool,
        AiUsageImportHomeHiroTool,
        AiUsesForgetTool,
        AiUsesListTool,
        AiUsesRefreshTool,
        AiUsesSetTool,
        AiImportHomeHiroTool,
        LocalServerCheckTool,
        LocalServerSetTool,
    )
    from .voice import (
        VoiceAddTool,
        VoiceCatalogTool,
        VoiceClipAddTool,
        VoiceClipCacheTool,
        VoiceClipDeleteTool,
        VoiceDeleteTool,
        VoiceDesignTool,
        VoiceProfilesListTool,
        VoiceTryTool,
        VoiceUsesListTool,
        VoiceUsesSetTool,
        VoiceVoicesTool,
        VoiceSoundsTool,
        VoiceImportHomeHiroTool,
    )
    from .ai_plans import PlanSignInTool, PlanSignOutTool, PlanStatusTool, PlanTestTool, PlanUpdateTool
    from .channel import (
        ChannelConfigSetTool,
        ChannelConfigShowTool,
        ChannelDisableTool,
        ChannelEnableTool,
        ChannelInstallTool,
        ChannelListTool,
        ChannelRemoveTool,
        ChannelSetupTool,
    )
    from .character import (
        CharacterCreateTool,
        CharacterDeleteTool,
        CharacterGetTool,
        CharacterListTool,
        CharacterUpdateTool,
        CharacterUploadPhotoTool,
    )
    from .conversation import (
        ConversationChannelClearMessagesTool,
        ConversationChannelCreateTool,
        ConversationChannelDeleteTool,
        ConversationChannelGetTool,
        ConversationChannelListTool,
        ConversationChannelUpdateTool,
        MessageHistoryTool,
        MessageReactTool,
        MessageSendTool,
    )
    from .device import DeviceAddTool, DeviceAssignTool, DeviceListTool, DeviceRevokeTool
    from .extension import (
        ExtensionAddressTool,
        ExtensionAddTool,
        ExtensionListTool,
        ExtensionNamesTool,
        ExtensionApprovalTool,
        ExtensionApproveTool,
        ExtensionPairAgainTool,
        ExtensionSignInTool,
        ExtensionRemoveTool,
    )
    from .extension_install import (
        ExtensionInstallSheetTool,
        ExtensionInstallPrepareTool,
        ExtensionInstallCancelTool,
        ExtensionInstallFinishTool,
        ExtensionInstallsTool,
        ExtensionStartTool,
        ExtensionStopTool,
        ExtensionInstallForgetTool,
        ExtensionUpgradeTool,
        ExtensionChannelInstallTool,
        ExtensionChannelUpgradeTool,
        ExtensionChannelRemoveTool,
    )
    from .extension_state import ExtensionStateTool
    from .notify import NotifyTool
    from .reminders import (
        ReminderKeepTool,
        ReminderEditTool,
        ReminderFindTool,
        ReminderListTool,
        ReminderMarkTool,
    )
    from .mind_events import (
        MindEventsTool,
        MindExtractionRunsTool,
        MindHeldTool,
        MindLooksTool,
        MindNoteTool,
        MindWakesTool,
    )
    from .person_memory import (
        PersonMemoryCorrectTool,
        PersonMemoryListTool,
        PersonMemoryPeopleTool,
        PersonMemoryRemoveTool,
        PersonMemorySkillsTool,
    )
    from .look_up import LookUpTool
    from .skills import SkillLeaveTool, SkillReadTool
    from .web import WebOpenTool, WebSearchTool
    from .jobs import JobClearTool, JobRunAgainTool, JobsTool
    from .sites import SitesAddTool, SitesListTool, SitesRemoveTool
    from .https import HttpsCertificateTool, HttpsRemoveTool, HttpsSetTool, HttpsStatusTool
    from .people import (
        OwnerSignInTool,
        PeopleListTool,
        PersonAddTool,
        PersonPhotoRemoveTool,
        PersonPhotoTool,
        PersonRemoveTool,
        PersonSignInRemoveTool,
        PersonSignInTool,
        PersonUpdateTool,
        AccessListTool,
        RoleAdminViewTool,
        RoleAddTool,
        RoleAdminTool,
        RoleRemoveTool,
        RoleRenameTool,
        RoleRightsTool,
        RoleSaysTool,
    )
    from .files import FilesHeadTool
    from .gateway import (
        GatewaySetupTool,
        GatewayStartTool,
        GatewayStatusTool,
        GatewayStopTool,
        GatewayTeardownTool,
    )
    from .image_gen import GenerateImageTool
    from .knowledge import (
        KnowledgeAnswerTool,
        KnowledgeCreateCategoryTool,
        KnowledgeCreateTagTool,
        KnowledgeDeleteDocumentTool,
        KnowledgeGetDocumentTool,
        KnowledgeIngestTool,
        KnowledgeJobStatusTool,
        KnowledgeListCategoriesTool,
        KnowledgeListDocumentsTool,
        KnowledgeListTagsTool,
        KnowledgeReingestDocumentTool,
        KnowledgeScanFolderTool,
        KnowledgeSearchTool,
        KnowledgeUpdateDocumentMetadataTool,
    )
    from .knowledge_graph import (
        KnowledgeGraphExportTool,
        KnowledgeGraphIngestBatchTool,
        KnowledgeGraphIngestTool,
    )
    from .llm_catalog import (
        LlmCatalogGetModelTool,
        LlmCatalogListModelsTool,
        LlmCatalogListProvidersTool,
    )
    from .logs import LogProblemsTool, LogSearchTool, LogStoriesTool, LogStoryTool, LogTailTool
    from .media import DescribeImageTool, TranscribeTool
    from .memory import MemoryClearTool, MemoryListTool
    from .policy import PolicyGetTool
    from .provider import (
        AvailableModelsListTool,
        ProviderAddApiKeyTool,
        ProviderCheckEndpointTool,
        ProviderCheckKeyTool,
        ProviderEnvKeysAddTool,
        ProviderEnvKeysTool,
        ProviderListConfiguredTool,
        ProviderRemoveTool,
        ProviderSetEndpointTool,
    )
    from .server import (
        RestartTool,
        SetupTool,
        StartTool,
        StatusTool,
        StopTool,
        TeardownTool,
        UninstallTool,
        UpgradeTool,
    )
    from .service import (
        InstallStepsTool,
        ServiceInstallTool,
        ServiceStartTool,
        ServiceStatusTool,
        ServiceStopTool,
        ServiceUninstallTool,
    )
    from .setup_items import (SetupFillTool, SetupLinkTool, SetupListTool, SetupModelsSaveTool, SetupModelsTool,
                              SetupProvidersTool, SetupFoundTool, SetupWhatsNewSeenTool, SetupWhatsNewTool)
    from .workspace import (
        WorkspaceCreateTool,
        WorkspaceListTool,
        WorkspaceRemoveTool,
        WorkspaceShowTool,
        WorkspaceUpdateTool,
    )

    return [
        CharacterListTool(),
        CharacterGetTool(),
        CharacterCreateTool(),
        CharacterUpdateTool(),
        CharacterDeleteTool(),
        CharacterUploadPhotoTool(),
        DeviceAddTool(),
        DeviceAssignTool(),
        DeviceListTool(),
        DeviceRevokeTool(),
        ExtensionAddTool(),
        ExtensionListTool(),
        ExtensionRemoveTool(),
        ExtensionPairAgainTool(),
        ExtensionSignInTool(),
        ExtensionAddressTool(),
        ExtensionNamesTool(),
        ExtensionApprovalTool(),
        ExtensionApproveTool(),
        ExtensionInstallSheetTool(),
        ExtensionInstallPrepareTool(),
        ExtensionInstallCancelTool(),
        ExtensionInstallFinishTool(),
        ExtensionInstallsTool(),
        ExtensionStartTool(),
        ExtensionStopTool(),
        ExtensionInstallForgetTool(),
        ExtensionUpgradeTool(),
        ExtensionChannelInstallTool(),
        ExtensionChannelUpgradeTool(),
        ExtensionChannelRemoveTool(),
        ExtensionStateTool(),
        SitesListTool(),
        SitesAddTool(),
        SitesRemoveTool(),
        HttpsStatusTool(),
        HttpsSetTool(),
        HttpsRemoveTool(),
        HttpsCertificateTool(),
        AiProfilesListTool(),
        AiProfileRestoreDefaultTool(),
        AiTryTool(),
        AiUsageTool(),
        AiUsageImportHomeHiroTool(),
        VoiceAddTool(),
        VoiceCatalogTool(),
        VoiceClipAddTool(),
        VoiceClipCacheTool(),
        VoiceClipDeleteTool(),
        VoiceDeleteTool(),
        VoiceDesignTool(),
        VoiceProfilesListTool(),
        VoiceTryTool(),
        VoiceUsesListTool(),
        VoiceUsesSetTool(),
        VoiceVoicesTool(),
        VoiceSoundsTool(),
        VoiceImportHomeHiroTool(),
        AiUsesListTool(),
        PreferencesUpdateTool(),
        AiUsesSetTool(),
        AiUsesForgetTool(),
        AiUsesRefreshTool(),
        LocalServerCheckTool(),
        LocalServerSetTool(),
        AiImportHomeHiroTool(),
        PlanStatusTool(),
        PlanSignInTool(),
        PlanSignOutTool(),
        PlanUpdateTool(),
        PlanTestTool(),
        NotifyTool(),
        ReminderKeepTool(),
        ReminderFindTool(),
        ReminderListTool(),
        ReminderMarkTool(),
        ReminderEditTool(),
        SkillReadTool(),
        SkillLeaveTool(),
        LookUpTool(),
        # the web (Hiro Harness)
        WebSearchTool(),
        WebOpenTool(),
        MindEventsTool(),
        MindHeldTool(),
        MindLooksTool(),
        MindWakesTool(),
        MindExtractionRunsTool(),
        MindNoteTool(),
        PersonMemoryPeopleTool(),
        PersonMemoryListTool(),
        PersonMemoryCorrectTool(),
        PersonMemoryRemoveTool(),
        PersonMemorySkillsTool(),
        JobsTool(),
        JobRunAgainTool(),
        JobClearTool(),
        OwnerSignInTool(),
        PeopleListTool(),
        PersonAddTool(),
        PersonPhotoRemoveTool(),
        PersonPhotoTool(),
        PersonRemoveTool(),
        PersonSignInRemoveTool(),
        PersonSignInTool(),
        PersonUpdateTool(),
        AccessListTool(),
        RoleAdminViewTool(),
        RoleAddTool(),
        RoleAdminTool(),
        RoleRemoveTool(),
        RoleRenameTool(),
        RoleRightsTool(),
        RoleSaysTool(),
        FilesHeadTool(),
        ChannelListTool(),
        ChannelInstallTool(),
        ChannelSetupTool(),
        ChannelEnableTool(),
        ChannelDisableTool(),
        ChannelRemoveTool(),
        ChannelConfigSetTool(),  # `hiro channel config --set`, run by the running core (its one writer)
        ChannelConfigShowTool(),  # `hiro channel config`, read where the databases' writer is
        ConversationChannelListTool(),
        ConversationChannelCreateTool(),
        ConversationChannelUpdateTool(),
        ConversationChannelDeleteTool(),
        ConversationChannelClearMessagesTool(),
        ConversationChannelGetTool(),
        MessageHistoryTool(),
        MessageReactTool(),
        MessageSendTool(),
        WorkspaceListTool(),
        WorkspaceCreateTool(),
        WorkspaceRemoveTool(),
        WorkspaceUpdateTool(),
        WorkspaceShowTool(),
        SetupTool(),
        StartTool(),
        StopTool(),
        RestartTool(),
        StatusTool(),
        TeardownTool(),
        UninstallTool(),
        UpgradeTool(),
        InstallStepsTool(),
        SetupListTool(),
        SetupFillTool(),
        SetupLinkTool(),
        SetupFoundTool(),
        SetupProvidersTool(),
        SetupModelsTool(),
        SetupModelsSaveTool(),
        SetupWhatsNewTool(),
        SetupWhatsNewSeenTool(),
        ServiceInstallTool(),
        ServiceUninstallTool(),
        ServiceStatusTool(),
        ServiceStartTool(),
        ServiceStopTool(),
        PolicyGetTool(),
        GatewayStatusTool(),
        GatewayStartTool(),
        GatewayStopTool(),
        GatewaySetupTool(),
        GatewayTeardownTool(),
        TranscribeTool(),
        DescribeImageTool(),
        GenerateImageTool(),
        MemoryListTool(),
        MemoryClearTool(),
        KnowledgeScanFolderTool(),
        KnowledgeIngestTool(),
        KnowledgeJobStatusTool(),
        KnowledgeSearchTool(),
        KnowledgeAnswerTool(),
        KnowledgeListDocumentsTool(),
        KnowledgeGetDocumentTool(),
        KnowledgeDeleteDocumentTool(),
        KnowledgeReingestDocumentTool(),
        KnowledgeUpdateDocumentMetadataTool(),
        KnowledgeListTagsTool(),
        KnowledgeListCategoriesTool(),
        KnowledgeCreateCategoryTool(),
        KnowledgeCreateTagTool(),
        KnowledgeGraphIngestTool(),
        KnowledgeGraphIngestBatchTool(),
        KnowledgeGraphExportTool(),
        LogSearchTool(),
        LogTailTool(),
        LogProblemsTool(),
        LogStoryTool(),
        LogStoriesTool(),
        LlmCatalogListProvidersTool(),
        LlmCatalogListModelsTool(),
        LlmCatalogGetModelTool(),
        ProviderAddApiKeyTool(),
        ProviderRemoveTool(),
        ProviderSetEndpointTool(),
        ProviderCheckEndpointTool(),
        ProviderCheckKeyTool(),
        ProviderEnvKeysTool(),
        ProviderEnvKeysAddTool(),
        ProviderListConfiguredTool(),
        AvailableModelsListTool(),
    ]


# Static type-checkers / IDE autocomplete see the real names here without
# making them runtime-imported. The actual runtime resolution is __getattr__.
if TYPE_CHECKING:  # pragma: no cover
    from .channel import (  # noqa: F401
        ChannelConfigSetTool,
        ChannelConfigShowTool,
        ChannelDisableTool,
        ChannelEnableTool,
        ChannelInstallTool,
        ChannelListTool,
        ChannelRemoveTool,
        ChannelSetupTool,
    )
    from .character import (  # noqa: F401
        CharacterCreateTool,
        CharacterDeleteTool,
        CharacterGetTool,
        CharacterListTool,
        CharacterUpdateTool,
        CharacterUploadPhotoTool,
    )
    from .conversation import (  # noqa: F401
        ConversationChannelClearMessagesTool,
        ConversationChannelCreateTool,
        ConversationChannelDeleteTool,
        ConversationChannelGetTool,
        ConversationChannelListTool,
        ConversationChannelUpdateTool,
        MessageHistoryTool,
        MessageReactTool,
        MessageSendTool,
    )
    from .device import (  # noqa: F401
        DeviceAddTool,
        DeviceAssignTool,
        DeviceListTool,
        DeviceRevokeTool,
    )
    from .extension import (  # noqa: F401
        ExtensionAddressTool,
        ExtensionAddTool,
        ExtensionListTool,
        ExtensionNamesTool,
        ExtensionApprovalTool,
        ExtensionApproveTool,
        ExtensionPairAgainTool,
        ExtensionSignInTool,
        ExtensionRemoveTool,
    )
    from .extension_install import (  # noqa: F401
        ExtensionInstallSheetTool,
        ExtensionInstallPrepareTool,
        ExtensionInstallCancelTool,
        ExtensionInstallFinishTool,
        ExtensionInstallsTool,
        ExtensionStartTool,
        ExtensionStopTool,
        ExtensionInstallForgetTool,
        ExtensionUpgradeTool,
        ExtensionChannelInstallTool,
        ExtensionChannelUpgradeTool,
        ExtensionChannelRemoveTool,
    )
    from .extension_state import ExtensionStateTool  # noqa: F401
    from .sites import SitesAddTool, SitesListTool, SitesRemoveTool  # noqa: F401
    from .https import HttpsCertificateTool, HttpsRemoveTool, HttpsSetTool, HttpsStatusTool  # noqa: F401
    from .notify import NotifyTool  # noqa: F401
    from .look_up import LookUpTool  # noqa: F401
    from .skills import SkillLeaveTool, SkillReadTool  # noqa: F401
    from .web import WebOpenTool, WebSearchTool  # noqa: F401
    from .reminders import (  # noqa: F401
        ReminderKeepTool,
        ReminderEditTool,
        ReminderFindTool,
        ReminderListTool,
        ReminderMarkTool,
    )
    from .people import (  # noqa: F401
        OwnerSignInTool,
        PeopleListTool,
        PersonAddTool,
        PersonPhotoRemoveTool,
        PersonPhotoTool,
        PersonRemoveTool,
        PersonSignInRemoveTool,
        PersonSignInTool,
        PersonUpdateTool,
        AccessListTool,
        RoleAdminViewTool,
        RoleAddTool,
        RoleAdminTool,
        RoleRemoveTool,
        RoleRenameTool,
        RoleRightsTool,
        RoleSaysTool,
    )
    from .files import FilesHeadTool  # noqa: F401
    from .gateway import (  # noqa: F401
        GatewaySetupTool,
        GatewayStartTool,
        GatewayStatusTool,
        GatewayStopTool,
        GatewayTeardownTool,
    )
    from .knowledge import (  # noqa: F401
        KnowledgeAnswerTool,
        KnowledgeCreateCategoryTool,
        KnowledgeCreateTagTool,
        KnowledgeDeleteDocumentTool,
        KnowledgeGetDocumentTool,
        KnowledgeIngestTool,
        KnowledgeJobStatusTool,
        KnowledgeListCategoriesTool,
        KnowledgeListDocumentsTool,
        KnowledgeListTagsTool,
        KnowledgeReingestDocumentTool,
        KnowledgeScanFolderTool,
        KnowledgeSearchTool,
        KnowledgeUpdateDocumentMetadataTool,
    )
    from .image_gen import GenerateImageTool  # noqa: F401
    from .knowledge_graph import (  # noqa: F401
        KnowledgeGraphExportTool,
        KnowledgeGraphIngestBatchTool,
        KnowledgeGraphIngestTool,
    )
    from .llm_catalog import (  # noqa: F401
        LlmCatalogGetModelTool,
        LlmCatalogListModelsTool,
        LlmCatalogListProvidersTool,
    )
    from .logs import LogProblemsTool, LogSearchTool, LogStoriesTool, LogStoryTool, LogTailTool  # noqa: F401
    from .media import DescribeImageTool, TranscribeTool  # noqa: F401
    from .memory import MemoryClearTool, MemoryListTool  # noqa: F401
    from .policy import PolicyGetTool  # noqa: F401
    from .provider import (  # noqa: F401
        AvailableModelsListTool,
        ProviderAddApiKeyTool,
        ProviderCheckEndpointTool,
        ProviderCheckKeyTool,
        ProviderEnvKeysAddTool,
        ProviderEnvKeysTool,
        ProviderListConfiguredTool,
        ProviderRemoveTool,
        ProviderSetEndpointTool,
    )
    from .server import (  # noqa: F401
        RestartTool,
        SetupTool,
        StartTool,
        StatusTool,
        StopTool,
        TeardownTool,
        UninstallTool,
        UpgradeTool,
    )
    from .service import (  # noqa: F401
        InstallStepsTool,
        ServiceInstallTool,
        ServiceStartTool,
        ServiceStatusTool,
        ServiceStopTool,
        ServiceUninstallTool,
    )
    from .setup_items import (  # noqa: F401
        SetupFillTool,
        SetupLinkTool,
        SetupListTool,
        SetupModelsSaveTool,
        SetupModelsTool,
        SetupProvidersTool,
        SetupFoundTool,
        SetupWhatsNewSeenTool,
        SetupWhatsNewTool,
    )
    from .workspace import (  # noqa: F401
        WorkspaceCreateTool,
        WorkspaceListTool,
        WorkspaceRemoveTool,
        WorkspaceShowTool,
        WorkspaceUpdateTool,
    )
