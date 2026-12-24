# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Canonical campaign instance identity stored in campaign.json."""

import os
import threading
import uuid
from datetime import datetime
from typing import Any, Dict, Optional

from utils.file_operations import safe_read_json, safe_write_json


CAMPAIGN_FILE = "modules/campaign.json"
_ID_FIELD = "campaign_instance_id"
_campaign_lock = threading.RLock()


def _read_campaign(path: str) -> Optional[Dict[str, Any]]:
    if not os.path.exists(path):
        return None
    campaign = safe_read_json(path)
    if not isinstance(campaign, dict):
        raise ValueError("Invalid campaign state; expected a JSON object")
    return campaign


def _instance_id(campaign: Dict[str, Any]) -> Optional[str]:
    value = campaign.get(_ID_FIELD)
    return value if isinstance(value, str) and value.strip() else None


def default_campaign_state() -> Dict[str, Any]:
    """Initial state for a fresh campaign instance."""
    return {
        "campaignName": "Fantasy Adventure Campaign",
        "currentModule": None,
        "hubModule": None,
        "completedModules": [],
        "availableModules": [],
        "hubs": {},
        "relationships": {},
        "artifacts": {},
        "worldState": {
            "keepOwnership": False,
            "majorDecisions": [],
            "crossModuleRelationships": {},
            "unlockedAreas": [],
            "hubEstablished": False,
        },
        "lastUpdated": datetime.now().isoformat(),
        "version": "1.0.0",
    }


def get_campaign_instance_id(path: str = CAMPAIGN_FILE) -> Optional[str]:
    """Read the persisted scope without creating or changing campaign state."""
    return _instance_id(_read_campaign(path) or {})


def get_or_create_campaign_instance_id(path: str = CAMPAIGN_FILE) -> Optional[str]:
    """Mint the scope atomically; never return an unpersisted ID."""
    with _campaign_lock:
        campaign = _read_campaign(path)
        if campaign is None:
            return write_campaign_state(path, default_campaign_state())
        return _instance_id(campaign) or write_campaign_state(path, campaign)


def write_campaign_state(path: str, data: Dict[str, Any]) -> Optional[str]:
    """Write campaign state, using disk identity rather than a manager cache."""
    with _campaign_lock:
        current = _read_campaign(path)
        instance_id = _instance_id(current or {}) or str(uuid.uuid4())
        return instance_id if safe_write_json(path, {**data, _ID_FIELD: instance_id}) else None


def restore_campaign_state(path: str, data: Dict[str, Any]) -> bool:
    """Restore the saved campaign identity, replacing the running instance."""
    with _campaign_lock:
        return safe_write_json(path, data)
