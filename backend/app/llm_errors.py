"""Actionable provider errors without exposing response text or credentials."""
import httpx


def failure_reason(error):
    if isinstance(error, httpx.HTTPStatusError):
        status = error.response.status_code
        try:
            body = error.response.json()
            details = body.get("error", {}) if isinstance(body, dict) else {}
            details = details if isinstance(details, dict) else {}
        except ValueError:
            details = {}
        code = details.get("code")
        code = code if isinstance(code, str) else None
        if status == 429:
            if code == "credit_balance_exhausted":
                return "The LLM provider's API credit balance is exhausted. Add API credits in your provider billing settings."
            if code in {"organization_spend_limit_exceeded", "project_spend_limit_exceeded", "organization_usage_limit_exceeded"}:
                return "The LLM provider's API spending or usage limit was reached. Review the account/project limits."
            if details.get("type") == "insufficient_quota" or code == "insufficient_quota":
                return "The LLM provider's API quota is exhausted. Check API billing, credits, and account/project limits."
            return "The LLM provider temporarily rate-limited requests. Wait before trying again."
        if status == 401:
            return "The LLM provider rejected the API key. Check LLM_API_KEY, then recreate the API and worker containers."
        if status == 403:
            return "The API key lacks permission for this LLM request. Check project and model access."
        if status == 404:
            return "The configured LLM endpoint or model was not found. Check LLM_BASE_URL and LLM_MODEL."
        if status in {400, 422}:
            return "The LLM provider rejected the request settings. Check model support for chat completions and JSON output."
        return "The LLM provider was unavailable. Try again later."
    if isinstance(error, httpx.TimeoutException):
        return "The LLM request timed out. Try again later or check the provider connection."
    if isinstance(error, httpx.HTTPError):
        return "The LLM was unavailable. Check the provider connection and LLM_BASE_URL."
    return "The LLM response did not match the required suggestion format."
