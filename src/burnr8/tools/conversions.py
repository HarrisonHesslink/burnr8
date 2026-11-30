from __future__ import annotations

import re
from typing import TYPE_CHECKING, Annotated

from pydantic import Field

if TYPE_CHECKING:
    from fastmcp import FastMCP

from burnr8.client import get_client
from burnr8.errors import handle_google_ads_errors
from burnr8.helpers import build_mutate_request, require_customer_id, run_gaql, validate_id

_CONVERSION_ACTION_QUERY = """
    SELECT
        conversion_action.id,
        conversion_action.name,
        conversion_action.type,
        conversion_action.category,
        conversion_action.status,
        conversion_action.counting_type,
        conversion_action.value_settings.default_value,
        conversion_action.value_settings.always_use_default_value,
        conversion_action.attribution_model_settings.attribution_model,
        conversion_action.click_through_lookback_window_days,
        conversion_action.view_through_lookback_window_days,
        conversion_action.include_in_conversions_metric,
        conversion_action.app_id
    FROM conversion_action
"""

VALID_CONVERSION_TYPES = {
    "WEBPAGE",
    "UPLOAD_CLICKS",
    "UPLOAD_CALLS",
    "CLICK_TO_CALL",
    "GOOGLE_PLAY_DOWNLOAD",
    "GOOGLE_PLAY_IN_APP_PURCHASE",
}
# Google Play conversions are tied to an Android app (requires a linked Google Play account).
APP_CONVERSION_TYPES = {"GOOGLE_PLAY_DOWNLOAD", "GOOGLE_PLAY_IN_APP_PURCHASE"}
# Store visit actions exist only when Google creates them (STORE_VISITS is read-only in v23).
_READ_ONLY_CONVERSION_TYPES = {"STORE_VISIT", "STORE_VISITS"}
# Android application ID (package name), e.g. com.example.app
_ANDROID_PACKAGE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+$")
VALID_CONVERSION_CATEGORIES = {
    "DEFAULT",
    "PAGE_VIEW",
    "PURCHASE",
    "SIGNUP",
    "SUBMIT_LEAD_FORM",
    "IMPORTED_LEAD",
    "DOWNLOAD",
    "ADD_TO_CART",
    "BEGIN_CHECKOUT",
}

# Broader set for list filtering — Google Ads returns many more categories
# than what we expose for creation (above).
_ALL_CONVERSION_CATEGORIES = VALID_CONVERSION_CATEGORIES | {
    "CONTACT",
    "BOOK_APPOINTMENT",
    "REQUEST_QUOTE",
    "GET_DIRECTIONS",
    "SUBMIT_LEAD_FORM",
    "SUBSCRIBE_PAID",
    "PHONE_CALL_LEAD",
    "IMPORTED_LEAD",
    "CONVERTED_LEAD",
    "QUALIFIED_LEAD",
    "STORE_SALE",
    "STORE_VISIT",
}
VALID_COUNTING_TYPES = {"ONE_PER_CLICK", "MANY_PER_CLICK"}
VALID_CONVERSION_STATUSES = {"ENABLED", "REMOVED", "HIDDEN"}


def register(mcp: FastMCP) -> None:
    @mcp.tool
    @handle_google_ads_errors
    def list_conversion_actions(
        customer_id: Annotated[
            str | None, Field(description="Google Ads customer ID (no dashes). Uses active account if not provided.")
        ] = None,
        status: Annotated[str | None, Field(description="Filter by status: ENABLED, REMOVED, HIDDEN")] = None,
        category: Annotated[str | None, Field(description="Filter by category: PURCHASE, LEAD, SIGNUP, etc.")] = None,
    ) -> list[dict] | dict:
        """List all conversion actions with their settings (name, type, category, status, counting type, value settings, attribution model, lookback windows, include_in_conversions)."""
        customer_id, cid_err = require_customer_id(customer_id)
        if cid_err:
            return cid_err

        where_clauses: list[str] = []
        if status is not None:
            status_upper = status.upper()
            if status_upper not in VALID_CONVERSION_STATUSES:
                return {
                    "error": True,
                    "message": f"Invalid status '{status}'. Must be one of: {', '.join(sorted(VALID_CONVERSION_STATUSES))}",
                }
            where_clauses.append(f"conversion_action.status = '{status_upper}'")
        if category is not None:
            category_upper = category.upper()
            if category_upper not in _ALL_CONVERSION_CATEGORIES:
                return {
                    "error": True,
                    "message": f"Invalid category '{category}'. Must be one of: {', '.join(sorted(_ALL_CONVERSION_CATEGORIES))}",
                }
            where_clauses.append(f"conversion_action.category = '{category_upper}'")

        client = get_client()
        query = _CONVERSION_ACTION_QUERY
        if where_clauses:
            query += " WHERE " + " AND ".join(where_clauses)
        query += " ORDER BY conversion_action.name"
        rows = run_gaql(client, customer_id, query)
        results = []
        for row in rows:
            ca = row.get("conversion_action", {})
            vs = ca.get("value_settings", {})
            am = ca.get("attribution_model_settings", {})
            results.append(
                {
                    "id": ca.get("id"),
                    "name": ca.get("name"),
                    "type": ca.get("type_", ca.get("type")),
                    "category": ca.get("category"),
                    "status": ca.get("status"),
                    "counting_type": ca.get("counting_type"),
                    "default_value": vs.get("default_value"),
                    "always_use_default_value": vs.get("always_use_default_value"),
                    "attribution_model": am.get("attribution_model"),
                    "click_lookback_days": ca.get("click_through_lookback_window_days"),
                    "view_lookback_days": ca.get("view_through_lookback_window_days"),
                    "include_in_conversions": ca.get("include_in_conversions_metric"),
                    "app_id": ca.get("app_id"),
                }
            )
        return results

    @mcp.tool
    @handle_google_ads_errors
    def get_conversion_action(
        conversion_action_id: Annotated[str, Field(description="Conversion action ID")],
        customer_id: Annotated[
            str | None, Field(description="Google Ads customer ID (no dashes). Uses active account if not provided.")
        ] = None,
    ) -> dict:
        """Get detailed info for a specific conversion action by ID."""
        customer_id, cid_err = require_customer_id(customer_id)
        if cid_err:
            return cid_err
        if err := validate_id(conversion_action_id, "conversion_action_id"):
            return {"error": True, "message": err}
        client = get_client()
        query = _CONVERSION_ACTION_QUERY + f" WHERE conversion_action.id = {conversion_action_id}"
        rows = run_gaql(client, customer_id, query)
        if rows:
            row = rows[0]
            ca = row.get("conversion_action", {})
            vs = ca.get("value_settings", {})
            am = ca.get("attribution_model_settings", {})
            return {
                "id": ca.get("id"),
                "name": ca.get("name"),
                "type": ca.get("type_", ca.get("type")),
                "category": ca.get("category"),
                "status": ca.get("status"),
                "counting_type": ca.get("counting_type"),
                "default_value": vs.get("default_value"),
                "always_use_default_value": vs.get("always_use_default_value"),
                "attribution_model": am.get("attribution_model"),
                "click_lookback_days": ca.get("click_through_lookback_window_days"),
                "view_lookback_days": ca.get("view_through_lookback_window_days"),
                "include_in_conversions": ca.get("include_in_conversions_metric"),
                "app_id": ca.get("app_id"),
            }
        return {"error": True, "message": "Conversion action not found"}

    @mcp.tool
    @handle_google_ads_errors
    def create_conversion_action(
        name: Annotated[str, Field(description="Name for the conversion action (e.g. 'Purchase', 'Sign Up')")],
        type: Annotated[
            str,
            Field(
                description="Conversion type: WEBPAGE, UPLOAD_CLICKS, UPLOAD_CALLS, CLICK_TO_CALL, "
                "GOOGLE_PLAY_DOWNLOAD (Play installs) or GOOGLE_PLAY_IN_APP_PURCHASE (Play in-app purchases). "
                "Google Play types need app_id and a Google Play account linked to the Google Ads account."
            ),
        ] = "WEBPAGE",
        category: Annotated[
            str,
            Field(
                description="Conversion category: DEFAULT, PAGE_VIEW, PURCHASE, SIGNUP, SUBMIT_LEAD_FORM, IMPORTED_LEAD, "
                "DOWNLOAD, ADD_TO_CART, BEGIN_CHECKOUT"
            ),
        ] = "DEFAULT",
        counting_type: Annotated[
            str, Field(description="Counting type: ONE_PER_CLICK or MANY_PER_CLICK")
        ] = "ONE_PER_CLICK",
        default_value: Annotated[float, Field(description="Default conversion value in dollars")] = 0.0,
        always_use_default_value: Annotated[
            bool, Field(description="If true, always use the default value instead of transaction-specific values")
        ] = False,
        app_id: Annotated[
            str | None,
            Field(
                description="Android application ID (package name, e.g. com.example.app). "
                "Required for GOOGLE_PLAY_* types, not allowed for others."
            ),
        ] = None,
        click_through_lookback_window_days: Annotated[
            int | None,
            Field(description="Click-through conversion window in days (1-90). Omit for Google's default."),
        ] = None,
        confirm: Annotated[bool, Field(description="Must be true to execute.")] = False,
        customer_id: Annotated[
            str | None, Field(description="Google Ads customer ID (no dashes). Uses active account if not provided.")
        ] = None,
    ) -> dict:
        """Create a new conversion action for tracking sign-ups, purchases, app installs, etc. Starts ENABLED by default."""
        customer_id, cid_err = require_customer_id(customer_id)
        if cid_err:
            return cid_err

        type_upper = type.upper()  # noqa: A001 — shadows builtin but is the MCP API parameter name
        if type_upper in _READ_ONLY_CONVERSION_TYPES:
            return {
                "error": True,
                "message": "Store visit conversion actions are created by Google and are read-only in the API.",
            }
        if type_upper not in VALID_CONVERSION_TYPES:
            return {
                "error": True,
                "message": f"Invalid type '{type}'. Must be one of: {', '.join(sorted(VALID_CONVERSION_TYPES))}",
            }

        category_upper = category.upper()
        if category_upper not in VALID_CONVERSION_CATEGORIES:
            return {
                "error": True,
                "message": f"Invalid category '{category}'. Must be one of: {', '.join(sorted(VALID_CONVERSION_CATEGORIES))}",
            }

        counting_upper = counting_type.upper()
        if counting_upper not in VALID_COUNTING_TYPES:
            return {
                "error": True,
                "message": f"Invalid counting_type '{counting_type}'. Must be one of: {', '.join(sorted(VALID_COUNTING_TYPES))}",
            }

        app_id_clean = app_id.strip() if app_id is not None else None
        if type_upper in APP_CONVERSION_TYPES:
            if not app_id_clean:
                return {"error": True, "message": f"app_id is required for {type_upper} (the Android package name)."}
            if not _ANDROID_PACKAGE_RE.match(app_id_clean):
                return {
                    "error": True,
                    "message": f"Invalid app_id '{app_id}'. Use the Android package name, e.g. com.example.app.",
                }
        elif app_id_clean:
            return {
                "error": True,
                "message": f"app_id only applies to Google Play types ({', '.join(sorted(APP_CONVERSION_TYPES))}).",
            }

        if type_upper == "GOOGLE_PLAY_IN_APP_PURCHASE" and always_use_default_value:
            # Observed with validate_only on API v23: always_use_default_value=true is rejected here.
            return {
                "error": True,
                "message": "Google Play in-app purchases report their own value, so always_use_default_value can't be true. "
                "default_value is still allowed.",
            }

        if click_through_lookback_window_days is not None and not 1 <= click_through_lookback_window_days <= 90:
            return {"error": True, "message": "click_through_lookback_window_days must be between 1 and 90."}

        client = get_client()
        conversion_action_service = client.get_service("ConversionActionService")

        operation = client.get_type("ConversionActionOperation")
        action = operation.create

        action.name = name
        action.status = client.enums.ConversionActionStatusEnum.ENABLED

        # Resolve only the requested enum members. Building every member eagerly crashed the
        # whole tool whenever one name was missing from the API version (v23 has no
        # STORE_VISIT type member and no plain LEAD category).
        type_enum = getattr(client.enums.ConversionActionTypeEnum, type_upper, None)
        if type_enum is None:
            return {
                "error": True,
                "message": f"Conversion type '{type_upper}' is not available in this Google Ads API version.",
            }
        category_enum = getattr(client.enums.ConversionActionCategoryEnum, category_upper, None)
        if category_enum is None:
            return {
                "error": True,
                "message": f"Category '{category_upper}' is not available in this Google Ads API version. "
                "For leads use a specific category such as SUBMIT_LEAD_FORM or IMPORTED_LEAD.",
            }

        action.type_ = type_enum
        if app_id_clean:
            action.app_id = app_id_clean
        if click_through_lookback_window_days is not None:
            action.click_through_lookback_window_days = click_through_lookback_window_days

        action.category = category_enum

        counting_map = {
            "ONE_PER_CLICK": client.enums.ConversionActionCountingTypeEnum.ONE_PER_CLICK,
            "MANY_PER_CLICK": client.enums.ConversionActionCountingTypeEnum.MANY_PER_CLICK,
        }
        action.counting_type = counting_map[counting_upper]

        # Value settings the API accepts (validate_only, API v23): Play installs reject
        # always_use_default_value=false, so a value sent for installs always uses it; Play
        # in-app purchases report their own value and take an optional fallback default.
        sent_default_value: float | None = default_value
        sent_always_use: bool | None = always_use_default_value
        if type_upper == "GOOGLE_PLAY_DOWNLOAD":
            if default_value:
                action.value_settings.default_value = default_value
                action.value_settings.always_use_default_value = True
                sent_always_use = True
            else:
                sent_default_value = sent_always_use = None
        elif type_upper == "GOOGLE_PLAY_IN_APP_PURCHASE":
            if default_value:
                action.value_settings.default_value = default_value
            else:
                sent_default_value = None
            sent_always_use = None
        else:
            action.value_settings.default_value = default_value
            action.value_settings.always_use_default_value = always_use_default_value

        response = conversion_action_service.mutate_conversion_actions(
            request=build_mutate_request(
                client, "MutateConversionActionsRequest", customer_id, [operation], validate_only=not confirm
            )
        )
        if not confirm:
            return {
                "warning": True,
                "validated": True,
                "message": f"Validation succeeded. This will create conversion action '{name}'. Set confirm=true to execute.",
            }

        resource_name = response.results[0].resource_name
        new_id = resource_name.split("/")[-1]
        return {
            "id": new_id,
            "resource_name": resource_name,
            "name": name,
            "type": type_upper,
            "category": category_upper,
            "status": "ENABLED",
            "counting_type": counting_upper,
            "default_value": sent_default_value,
            "always_use_default_value": sent_always_use,
            "app_id": app_id_clean,
            "click_through_lookback_window_days": click_through_lookback_window_days,
        }

    @mcp.tool
    @handle_google_ads_errors
    def update_conversion_action(
        conversion_action_id: Annotated[str, Field(description="Conversion action ID to update")],
        name: Annotated[str | None, Field(description="New name for the conversion action")] = None,
        status: Annotated[str | None, Field(description="New status: ENABLED, REMOVED, or HIDDEN")] = None,
        counting_type: Annotated[
            str | None, Field(description="New counting type: ONE_PER_CLICK or MANY_PER_CLICK")
        ] = None,
        default_value: Annotated[float | None, Field(description="New default conversion value in dollars")] = None,
        always_use_default_value: Annotated[
            bool | None,
            Field(description="If true, always use the default value instead of transaction-specific values"),
        ] = None,
        confirm: Annotated[bool, Field(description="Must be true to execute.")] = False,
        customer_id: Annotated[
            str | None, Field(description="Google Ads customer ID (no dashes). Uses active account if not provided.")
        ] = None,
    ) -> dict:
        """Update a conversion action's name, value, status, or counting type."""
        customer_id, cid_err = require_customer_id(customer_id)
        if cid_err:
            return cid_err
        if err := validate_id(conversion_action_id, "conversion_action_id"):
            return {"error": True, "message": err}

        client = get_client()
        conversion_action_service = client.get_service("ConversionActionService")

        operation = client.get_type("ConversionActionOperation")
        action = operation.update
        action.resource_name = conversion_action_service.conversion_action_path(customer_id, conversion_action_id)

        field_mask = []

        if name is not None:
            action.name = name
            field_mask.append("name")

        if status is not None:
            status_upper = status.upper()
            if status_upper not in VALID_CONVERSION_STATUSES:
                return {
                    "error": True,
                    "message": f"Invalid status '{status}'. Must be one of: {', '.join(sorted(VALID_CONVERSION_STATUSES))}",
                }
            status_map = {
                "ENABLED": client.enums.ConversionActionStatusEnum.ENABLED,
                "REMOVED": client.enums.ConversionActionStatusEnum.REMOVED,
                "HIDDEN": client.enums.ConversionActionStatusEnum.HIDDEN,
            }
            action.status = status_map[status_upper]
            field_mask.append("status")

        if counting_type is not None:
            counting_upper = counting_type.upper()
            if counting_upper not in VALID_COUNTING_TYPES:
                return {
                    "error": True,
                    "message": f"Invalid counting_type '{counting_type}'. Must be one of: {', '.join(sorted(VALID_COUNTING_TYPES))}",
                }
            counting_map = {
                "ONE_PER_CLICK": client.enums.ConversionActionCountingTypeEnum.ONE_PER_CLICK,
                "MANY_PER_CLICK": client.enums.ConversionActionCountingTypeEnum.MANY_PER_CLICK,
            }
            action.counting_type = counting_map[counting_upper]
            field_mask.append("counting_type")

        if default_value is not None:
            action.value_settings.default_value = default_value
            field_mask.append("value_settings.default_value")

        if always_use_default_value is not None:
            action.value_settings.always_use_default_value = always_use_default_value
            field_mask.append("value_settings.always_use_default_value")

        if not field_mask:
            return {"error": True, "message": "No fields to update"}

        operation.update_mask.paths.extend(field_mask)

        response = conversion_action_service.mutate_conversion_actions(
            request=build_mutate_request(
                client, "MutateConversionActionsRequest", customer_id, [operation], validate_only=not confirm
            )
        )
        if not confirm:
            return {
                "warning": True,
                "validated": True,
                "message": f"Validation succeeded. This will update conversion action '{conversion_action_id}'. Set confirm=true to execute.",
            }

        return {"resource_name": response.results[0].resource_name, "updated_fields": field_mask}
