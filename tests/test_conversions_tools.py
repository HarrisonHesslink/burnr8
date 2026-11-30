"""Tests for burnr8.tools.conversions — list/get with filters, new fields."""

from unittest.mock import patch

from burnr8.session import set_active_account
from burnr8.tools.conversions import VALID_CONVERSION_CATEGORIES, VALID_CONVERSION_STATUSES

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _conversion_action_row(
    cid="700",
    name="Purchase",
    action_type="WEBPAGE",
    category="PURCHASE",
    status="ENABLED",
    counting_type="ONE_PER_CLICK",
    default_value=0.0,
    always_use_default=False,
    attribution_model="GOOGLE_ADS_LAST_CLICK",
    app_id=None,
    click_lookback_days=30,
    view_lookback_days=1,
    include_in_conversions=True,
):
    return {
        "conversion_action": {
            "id": cid,
            "name": name,
            "type": action_type,
            "category": category,
            "status": status,
            "counting_type": counting_type,
            "value_settings": {
                "default_value": default_value,
                "always_use_default_value": always_use_default,
            },
            "attribution_model_settings": {
                "attribution_model": attribution_model,
            },
            **({"app_id": app_id} if app_id is not None else {}),
            "click_through_lookback_window_days": click_lookback_days,
            "view_through_lookback_window_days": view_lookback_days,
            "include_in_conversions_metric": include_in_conversions,
        }
    }


def _register_tool(name):
    """Register conversion tools and return the one matching *name*."""
    from burnr8.tools.conversions import register

    captured = {}

    class _Capture:
        def tool(self, fn):
            if fn.__name__ == name:
                def wrapper(*args, **kwargs):
                    import inspect
                    if "confirm" in inspect.signature(fn).parameters and "confirm" not in kwargs:
                        kwargs["confirm"] = True
                    return fn(*args, **kwargs)
                captured["func"] = wrapper
            return fn

    cap = _Capture()
    register(cap)
    return captured["func"]


# ---------------------------------------------------------------------------
# Validation sets
# ---------------------------------------------------------------------------


class TestValidationSets:
    def test_valid_statuses(self):
        assert {"ENABLED", "REMOVED", "HIDDEN"} == VALID_CONVERSION_STATUSES

    def test_valid_categories(self):
        assert "PURCHASE" in VALID_CONVERSION_CATEGORIES
        assert "SUBMIT_LEAD_FORM" in VALID_CONVERSION_CATEGORIES
        assert "SIGNUP" in VALID_CONVERSION_CATEGORIES
        # API v23 has no plain LEAD category.
        assert "LEAD" not in VALID_CONVERSION_CATEGORIES
        assert len(VALID_CONVERSION_CATEGORIES) == 9


# ---------------------------------------------------------------------------
# list_conversion_actions — new fields
# ---------------------------------------------------------------------------


class TestListConversionActionsNewFields:
    def test_returns_activity_fields(self, mock_ads_client):
        set_active_account("1234567890")
        mock_ads_client["set_gaql"](
            {
                "FROM conversion_action": [
                    _conversion_action_row(
                        action_type="GOOGLE_PLAY_DOWNLOAD",
                        category="DOWNLOAD",
                        app_id="com.example.app",
                        click_lookback_days=30,
                        view_lookback_days=1,
                        include_in_conversions=True,
                    ),
                ],
            }
        )

        tool = _register_tool("list_conversion_actions")
        result = tool(customer_id="1234567890")

        assert isinstance(result, list)
        assert len(result) == 1
        row = result[0]
        assert row["app_id"] == "com.example.app"
        assert row["click_lookback_days"] == 30
        assert row["view_lookback_days"] == 1
        assert row["include_in_conversions"] is True

    def test_returns_none_for_missing_activity_fields(self, mock_ads_client):
        set_active_account("1234567890")
        mock_ads_client["set_gaql"](
            {
                "FROM conversion_action": [
                    {
                        "conversion_action": {
                            "id": "700",
                            "name": "Legacy Action",
                            "type": "WEBPAGE",
                            "category": "DEFAULT",
                            "status": "ENABLED",
                            "counting_type": "ONE_PER_CLICK",
                            "value_settings": {},
                            "attribution_model_settings": {},
                        }
                    }
                ],
            }
        )

        tool = _register_tool("list_conversion_actions")
        result = tool(customer_id="1234567890")

        row = result[0]
        assert row["app_id"] is None
        assert row["click_lookback_days"] is None
        assert row["view_lookback_days"] is None
        assert row["include_in_conversions"] is None

    def test_output_has_all_expected_keys(self, mock_ads_client):
        set_active_account("1234567890")
        mock_ads_client["set_gaql"](
            {"FROM conversion_action": [_conversion_action_row()]}
        )

        tool = _register_tool("list_conversion_actions")
        result = tool(customer_id="1234567890")

        expected_keys = {
            "id",
            "name",
            "type",
            "category",
            "status",
            "counting_type",
            "default_value",
            "always_use_default_value",
            "attribution_model",
            "click_lookback_days",
            "view_lookback_days",
            "include_in_conversions",
            "app_id",
        }
        assert set(result[0].keys()) == expected_keys


# ---------------------------------------------------------------------------
# list_conversion_actions — status filter
# ---------------------------------------------------------------------------


class TestListConversionActionsStatusFilter:
    def test_filter_by_status_enabled(self, mock_ads_client):
        set_active_account("1234567890")
        mock_ads_client["set_gaql"](
            {
                "FROM conversion_action": [
                    _conversion_action_row(status="ENABLED"),
                ],
            }
        )

        tool = _register_tool("list_conversion_actions")
        result = tool(customer_id="1234567890", status="ENABLED")

        assert isinstance(result, list)
        assert len(result) == 1
        assert result[0]["status"] == "ENABLED"

    def test_invalid_status_returns_error(self, mock_ads_client):
        set_active_account("1234567890")

        tool = _register_tool("list_conversion_actions")
        result = tool(customer_id="1234567890", status="BOGUS")

        assert result["error"] is True
        assert "Invalid status" in result["message"]

    def test_status_case_insensitive(self, mock_ads_client):
        set_active_account("1234567890")
        mock_ads_client["set_gaql"](
            {"FROM conversion_action": [_conversion_action_row(status="HIDDEN")]}
        )

        tool = _register_tool("list_conversion_actions")
        result = tool(customer_id="1234567890", status="hidden")

        assert isinstance(result, list)

    def test_status_filter_gaql_where_clause(self, mock_ads_client):
        """Verify the GAQL query contains the correct WHERE clause."""
        set_active_account("1234567890")
        queries = []

        with patch("burnr8.tools.conversions.run_gaql") as mock_rg:
            def _capture(_client, _cid, query, limit=0):
                queries.append(query)
                return [_conversion_action_row(status="ENABLED")]

            mock_rg.side_effect = _capture

            tool = _register_tool("list_conversion_actions")
            tool(customer_id="1234567890", status="ENABLED")

        assert len(queries) == 1
        assert "conversion_action.status = 'ENABLED'" in queries[0]


# ---------------------------------------------------------------------------
# list_conversion_actions — category filter
# ---------------------------------------------------------------------------


class TestListConversionActionsCategoryFilter:
    def test_filter_by_category_purchase(self, mock_ads_client):
        set_active_account("1234567890")
        mock_ads_client["set_gaql"](
            {
                "FROM conversion_action": [
                    _conversion_action_row(category="PURCHASE"),
                ],
            }
        )

        tool = _register_tool("list_conversion_actions")
        result = tool(customer_id="1234567890", category="PURCHASE")

        assert isinstance(result, list)
        assert len(result) == 1
        assert result[0]["category"] == "PURCHASE"

    def test_invalid_category_returns_error(self, mock_ads_client):
        set_active_account("1234567890")

        tool = _register_tool("list_conversion_actions")
        result = tool(customer_id="1234567890", category="FAKE_CATEGORY")

        assert result["error"] is True
        assert "Invalid category" in result["message"]

    def test_category_case_insensitive(self, mock_ads_client):
        set_active_account("1234567890")
        mock_ads_client["set_gaql"](
            {"FROM conversion_action": [_conversion_action_row(category="SUBMIT_LEAD_FORM")]}
        )

        tool = _register_tool("list_conversion_actions")
        result = tool(customer_id="1234567890", category="submit_lead_form")

        assert isinstance(result, list)

    def test_filter_by_extended_category(self, mock_ads_client):
        """Categories like CONTACT exist in Google Ads but not in the create-only set."""
        set_active_account("1234567890")
        mock_ads_client["set_gaql"](
            {"FROM conversion_action": [_conversion_action_row(category="CONTACT")]}
        )

        tool = _register_tool("list_conversion_actions")
        result = tool(customer_id="1234567890", category="CONTACT")

        assert isinstance(result, list)
        assert len(result) == 1

    def test_category_filter_gaql_where_clause(self, mock_ads_client):
        """Verify the GAQL query contains the correct WHERE clause."""
        set_active_account("1234567890")
        queries = []

        with patch("burnr8.tools.conversions.run_gaql") as mock_rg:
            def _capture(_client, _cid, query, limit=0):
                queries.append(query)
                return [_conversion_action_row(category="PURCHASE")]

            mock_rg.side_effect = _capture

            tool = _register_tool("list_conversion_actions")
            tool(customer_id="1234567890", category="PURCHASE")

        assert len(queries) == 1
        assert "conversion_action.category = 'PURCHASE'" in queries[0]

    def test_combined_status_and_category_filter(self, mock_ads_client):
        set_active_account("1234567890")
        mock_ads_client["set_gaql"](
            {
                "FROM conversion_action": [
                    _conversion_action_row(status="ENABLED", category="SUBMIT_LEAD_FORM"),
                ],
            }
        )

        tool = _register_tool("list_conversion_actions")
        result = tool(customer_id="1234567890", status="ENABLED", category="SUBMIT_LEAD_FORM")

        assert isinstance(result, list)
        assert len(result) == 1

    def test_combined_filter_gaql_where_clause(self, mock_ads_client):
        """Verify combined filters produce correct GAQL with AND."""
        set_active_account("1234567890")
        queries = []

        with patch("burnr8.tools.conversions.run_gaql") as mock_rg:
            def _capture(_client, _cid, query, limit=0):
                queries.append(query)
                return [_conversion_action_row(status="ENABLED", category="SUBMIT_LEAD_FORM")]

            mock_rg.side_effect = _capture

            tool = _register_tool("list_conversion_actions")
            tool(customer_id="1234567890", status="ENABLED", category="SUBMIT_LEAD_FORM")

        assert len(queries) == 1
        assert "conversion_action.status = 'ENABLED'" in queries[0]
        assert "conversion_action.category = 'SUBMIT_LEAD_FORM'" in queries[0]
        assert " AND " in queries[0]


# ---------------------------------------------------------------------------
# list_conversion_actions — no filter (default)
# ---------------------------------------------------------------------------


class TestListConversionActionsNoFilter:
    def test_returns_all_actions(self, mock_ads_client):
        set_active_account("1234567890")
        mock_ads_client["set_gaql"](
            {
                "FROM conversion_action": [
                    _conversion_action_row(cid="700", name="Purchase"),
                    _conversion_action_row(cid="701", name="Signup", category="SIGNUP"),
                ],
            }
        )

        tool = _register_tool("list_conversion_actions")
        result = tool(customer_id="1234567890")

        assert isinstance(result, list)
        assert len(result) == 2

    def test_empty_list(self, mock_ads_client):
        set_active_account("1234567890")
        mock_ads_client["set_gaql"]({})

        tool = _register_tool("list_conversion_actions")
        result = tool(customer_id="1234567890")

        assert isinstance(result, list)
        assert len(result) == 0


# ---------------------------------------------------------------------------
# get_conversion_action — new fields
# ---------------------------------------------------------------------------


class TestGetConversionActionNewFields:
    def test_returns_activity_fields(self, mock_ads_client):
        set_active_account("1234567890")
        mock_ads_client["set_gaql"](
            {
                "FROM conversion_action": [
                    _conversion_action_row(
                        cid="700",
                        action_type="GOOGLE_PLAY_IN_APP_PURCHASE",
                        app_id="com.example.app",
                        click_lookback_days=90,
                        view_lookback_days=7,
                        include_in_conversions=False,
                    ),
                ],
            }
        )

        tool = _register_tool("get_conversion_action")
        result = tool(conversion_action_id="700", customer_id="1234567890")

        assert result["app_id"] == "com.example.app"
        assert result["click_lookback_days"] == 90
        assert result["view_lookback_days"] == 7
        assert result["include_in_conversions"] is False


# ---------------------------------------------------------------------------
# No active account
# ---------------------------------------------------------------------------


class TestNoActiveAccount:
    def test_list_no_account(self, mock_ads_client):
        tool = _register_tool("list_conversion_actions")
        result = tool()

        assert result["error"] is True
        assert "No customer_id" in result["message"]

    def test_get_no_account(self, mock_ads_client):
        tool = _register_tool("get_conversion_action")
        result = tool(conversion_action_id="700")

        assert result["error"] is True
        assert "No customer_id" in result["message"]


# ---------------------------------------------------------------------------
# list/get query — fields the Google Ads API (v23) accepts
# ---------------------------------------------------------------------------


class TestConversionActionQuery:
    def test_query_selects_app_id_and_not_removed_field(self):
        from burnr8.tools.conversions import _CONVERSION_ACTION_QUERY

        assert "conversion_action.app_id" in _CONVERSION_ACTION_QUERY
        # v23 rejects this field ("Unrecognized field"), which failed every list/get call.
        assert "most_recent_conversion_date" not in _CONVERSION_ACTION_QUERY


# ---------------------------------------------------------------------------
# create_conversion_action — Google Play types
# ---------------------------------------------------------------------------


def _created_action(mock_ads_client):
    service = mock_ads_client["client"].get_service("ConversionActionService")
    request = service.mutate_conversion_actions.call_args.kwargs["request"]
    return request, request.operations[0].create


class TestCreateGooglePlayConversionAction:
    def test_play_install_sets_type_app_and_window(self, mock_ads_client):
        set_active_account("1234567890")
        tool = _register_tool("create_conversion_action")
        result = tool(
            name="Google Play installs",
            type="google_play_download",
            category="DOWNLOAD",
            app_id=" com.example.app ",
            click_through_lookback_window_days=30,
            customer_id="1234567890",
        )

        assert result["type"] == "GOOGLE_PLAY_DOWNLOAD"
        assert result["app_id"] == "com.example.app"
        assert result["click_through_lookback_window_days"] == 30
        request, action = _created_action(mock_ads_client)
        enums = mock_ads_client["client"].enums
        assert action.type_ == enums.ConversionActionTypeEnum.GOOGLE_PLAY_DOWNLOAD
        assert action.app_id == "com.example.app"
        assert action.click_through_lookback_window_days == 30
        assert request.validate_only is False

    def test_play_in_app_purchase(self, mock_ads_client):
        set_active_account("1234567890")
        tool = _register_tool("create_conversion_action")
        result = tool(
            name="Google Play in-app purchases",
            type="GOOGLE_PLAY_IN_APP_PURCHASE",
            category="PURCHASE",
            app_id="com.example.app",
            click_through_lookback_window_days=90,
            customer_id="1234567890",
        )

        assert result["type"] == "GOOGLE_PLAY_IN_APP_PURCHASE"
        _, action = _created_action(mock_ads_client)
        enums = mock_ads_client["client"].enums
        assert action.type_ == enums.ConversionActionTypeEnum.GOOGLE_PLAY_IN_APP_PURCHASE
        assert action.app_id == "com.example.app"

    def test_without_confirm_only_validates(self, mock_ads_client):
        set_active_account("1234567890")
        tool = _register_tool("create_conversion_action")
        result = tool(
            name="Google Play installs",
            type="GOOGLE_PLAY_DOWNLOAD",
            category="DOWNLOAD",
            app_id="com.example.app",
            confirm=False,
            customer_id="1234567890",
        )

        assert result["validated"] is True
        request, _ = _created_action(mock_ads_client)
        assert request.validate_only is True

    def test_play_type_requires_app_id(self, mock_ads_client):
        set_active_account("1234567890")
        tool = _register_tool("create_conversion_action")
        for app_id in (None, "", "   "):
            result = tool(name="Installs", type="GOOGLE_PLAY_DOWNLOAD", app_id=app_id, customer_id="1234567890")
            assert result["error"] is True
            assert "app_id is required" in result["message"]
        service = mock_ads_client["client"].get_service("ConversionActionService")
        service.mutate_conversion_actions.assert_not_called()

    def test_rejects_an_app_id_that_is_not_a_package_name(self, mock_ads_client):
        set_active_account("1234567890")
        tool = _register_tool("create_conversion_action")
        for app_id in ("example", "com.example app", "1com.example", "https://play.google.com/store/apps/details?id=com.example.app"):
            result = tool(name="Installs", type="GOOGLE_PLAY_DOWNLOAD", app_id=app_id, customer_id="1234567890")
            assert result["error"] is True, app_id
            assert "Invalid app_id" in result["message"]

    def test_app_id_not_allowed_for_web_types(self, mock_ads_client):
        set_active_account("1234567890")
        tool = _register_tool("create_conversion_action")
        result = tool(name="Purchase", type="WEBPAGE", app_id="com.example.app", customer_id="1234567890")
        assert result["error"] is True
        assert "only applies to Google Play" in result["message"]

    def test_lookback_window_bounds(self, mock_ads_client):
        set_active_account("1234567890")
        tool = _register_tool("create_conversion_action")
        for days in (0, 91, -5):
            result = tool(
                name="Installs",
                type="GOOGLE_PLAY_DOWNLOAD",
                app_id="com.example.app",
                click_through_lookback_window_days=days,
                customer_id="1234567890",
            )
            assert result["error"] is True
            assert "between 1 and 90" in result["message"]

    def test_web_type_unchanged_when_new_args_omitted(self, mock_ads_client):
        set_active_account("1234567890")
        tool = _register_tool("create_conversion_action")
        result = tool(name="Sign up", type="UPLOAD_CLICKS", category="SIGNUP", customer_id="1234567890")
        assert result["type"] == "UPLOAD_CLICKS"
        assert result["app_id"] is None
        assert result["click_through_lookback_window_days"] is None


# ---------------------------------------------------------------------------
# create_conversion_action — against the real Google Ads API v23 enums
# ---------------------------------------------------------------------------


def _use_real_enums(mock_ads_client):
    """Swap the MagicMock enums (which accept any name) for the installed library's v23 enums."""
    from google.ads.googleads.v23.enums.types.conversion_action_category import ConversionActionCategoryEnum
    from google.ads.googleads.v23.enums.types.conversion_action_counting_type import (
        ConversionActionCountingTypeEnum,
    )
    from google.ads.googleads.v23.enums.types.conversion_action_status import ConversionActionStatusEnum
    from google.ads.googleads.v23.enums.types.conversion_action_type import ConversionActionTypeEnum

    enums = mock_ads_client["client"].enums
    enums.ConversionActionTypeEnum = ConversionActionTypeEnum.ConversionActionType
    enums.ConversionActionCategoryEnum = ConversionActionCategoryEnum.ConversionActionCategory
    enums.ConversionActionCountingTypeEnum = ConversionActionCountingTypeEnum.ConversionActionCountingType
    enums.ConversionActionStatusEnum = ConversionActionStatusEnum.ConversionActionStatus
    return enums


class TestCreateConversionActionRealEnums:
    def test_every_accepted_type_resolves(self, mock_ads_client):
        from burnr8.tools.conversions import VALID_CONVERSION_TYPES

        set_active_account("1234567890")
        enums = _use_real_enums(mock_ads_client)
        tool = _register_tool("create_conversion_action")
        for type_name in sorted(VALID_CONVERSION_TYPES):
            app_id = "com.example.app" if type_name.startswith("GOOGLE_PLAY") else None
            result = tool(name=f"{type_name} action", type=type_name, category="DEFAULT", app_id=app_id,
                          confirm=False, customer_id="1234567890")
            assert result.get("validated") is True, (type_name, result)
        _, action = _created_action(mock_ads_client)
        assert action.type_ == enums.ConversionActionTypeEnum.WEBPAGE  # last in sorted order

    def test_store_visits_are_refused_as_read_only(self, mock_ads_client):
        set_active_account("1234567890")
        _use_real_enums(mock_ads_client)
        tool = _register_tool("create_conversion_action")
        for type_name in ("STORE_VISIT", "store_visits"):
            result = tool(name="Store visits", type=type_name, confirm=False, customer_id="1234567890")
            assert result["error"] is True
            assert "read-only" in result["message"]
        service = mock_ads_client["client"].get_service("ConversionActionService")
        service.mutate_conversion_actions.assert_not_called()

    def test_categories_resolve_or_explain(self, mock_ads_client):
        set_active_account("1234567890")
        _use_real_enums(mock_ads_client)
        tool = _register_tool("create_conversion_action")
        for category in sorted(VALID_CONVERSION_CATEGORIES):
            result = tool(name=f"{category} action", type="WEBPAGE", category=category, confirm=False,
                          customer_id="1234567890")
            assert result.get("validated") is True, (category, result)
        # v23 has no plain LEAD category: refused up front, never an AttributeError.
        result = tool(name="Lead", type="WEBPAGE", category="LEAD", confirm=False, customer_id="1234567890")
        assert result["error"] is True
        assert "SUBMIT_LEAD_FORM" in result["message"]


class TestPlayValueSettingsAndTypeKey:
    def test_play_actions_without_a_value_send_no_value_settings(self, mock_ads_client):
        set_active_account("1234567890")
        tool = _register_tool("create_conversion_action")
        for type_name in ("GOOGLE_PLAY_DOWNLOAD", "GOOGLE_PLAY_IN_APP_PURCHASE"):
            result = tool(name="Play", type=type_name, app_id="com.example.app", customer_id="1234567890")
            _, action = _created_action(mock_ads_client)
            # The API rejects always_use_default_value=false on installs, the tool's default.
            assert "value_settings" not in action._mock_children, type_name
            assert result["default_value"] is None and result["always_use_default_value"] is None

    def test_play_install_value_always_uses_the_default(self, mock_ads_client):
        set_active_account("1234567890")
        tool = _register_tool("create_conversion_action")
        result = tool(name="Installs", type="GOOGLE_PLAY_DOWNLOAD", app_id="com.example.app", default_value=2.5,
                      customer_id="1234567890")
        _, action = _created_action(mock_ads_client)
        assert action.value_settings.default_value == 2.5
        assert action.value_settings.always_use_default_value is True
        assert result["default_value"] == 2.5 and result["always_use_default_value"] is True

    def test_play_purchase_takes_a_fallback_value_but_not_always_use(self, mock_ads_client):
        set_active_account("1234567890")
        tool = _register_tool("create_conversion_action")
        result = tool(name="Purchases", type="GOOGLE_PLAY_IN_APP_PURCHASE", app_id="com.example.app",
                      default_value=9.99, customer_id="1234567890")
        _, action = _created_action(mock_ads_client)
        assert action.value_settings.default_value == 9.99
        assert "always_use_default_value" not in action.value_settings._mock_children
        assert result["default_value"] == 9.99 and result["always_use_default_value"] is None

        refused = tool(name="Purchases", type="GOOGLE_PLAY_IN_APP_PURCHASE", app_id="com.example.app",
                       always_use_default_value=True, customer_id="1234567890")
        assert refused["error"] is True
        assert "report their own value" in refused["message"]

    def test_web_actions_still_send_value_settings(self, mock_ads_client):
        set_active_account("1234567890")
        tool = _register_tool("create_conversion_action")
        tool(name="Purchase", type="WEBPAGE", category="PURCHASE", default_value=9.99, customer_id="1234567890")
        _, action = _created_action(mock_ads_client)
        assert action.value_settings.default_value == 9.99

    def test_list_and_get_read_the_proto_plus_type_key(self, mock_ads_client):
        set_active_account("1234567890")
        row = _conversion_action_row(action_type="GOOGLE_PLAY_DOWNLOAD")
        row["conversion_action"]["type_"] = row["conversion_action"].pop("type")
        mock_ads_client["set_gaql"]({"FROM conversion_action": [row]})
        result = _register_tool("list_conversion_actions")(customer_id="1234567890")
        assert result[0]["type"] == "GOOGLE_PLAY_DOWNLOAD"
        got = _register_tool("get_conversion_action")(conversion_action_id="700", customer_id="1234567890")
        assert got["type"] == "GOOGLE_PLAY_DOWNLOAD"
