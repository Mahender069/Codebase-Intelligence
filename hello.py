

import asyncio
import os
import sys

import httpx


API_KEY = os.getenv("GEMINI_API_KEY", "").strip()

# Optionally override this using the GEMINI_MODEL environment variable.
MODEL = os.getenv("GEMINI_MODEL", "gemini-3-flash-preview").strip()

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


async def main():
    if not API_KEY:
        print("ERROR: GEMINI_API_KEY environment variable is missing.")
        sys.exit(1)

    timeout = httpx.Timeout(30.0, connect=10.0)

    async with httpx.AsyncClient(timeout=timeout) as client:
        headers = {"x-goog-api-key": API_KEY}

        # 1. Check API key and list available models.
        print("Checking Gemini API and available models...")

        try:
            response = await client.get(
                f"{BASE_URL}/models",
                headers=headers,
            )
            response.raise_for_status()
            data = response.json()

        except httpx.HTTPStatusError as exc:
            print(f"Model-list request failed: HTTP {exc.response.status_code}")
            print(exc.response.text[:2000])
            sys.exit(1)

        except httpx.RequestError as exc:
            print(f"Network error: {exc}")
            sys.exit(1)

        models = data.get("models", [])
        print(f"API key accepted. Models returned: {len(models)}")

        available = [
            item["name"].removeprefix("models/")
            for item in models
            if "generateContent"
            in item.get("supportedGenerationMethods", [])
        ]

        print("\nModels supporting generateContent:")
        for name in available:
            print(f"  - {name}")

        if MODEL not in available:
            print(f"\nWARNING: {MODEL} was not listed as available.")
            print("Check the model ID and API access before proceeding.")

        # 2. Test actual text generation.
        print(f"\nTesting text generation with {MODEL}...")

        url = f"{BASE_URL}/models/{MODEL}:generateContent"
        payload = {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"text": "Reply with exactly: Gemini client works"}
                    ],
                }
            ],
            "generationConfig": {
                "temperature": 0,
                "maxOutputTokens": 50,
            },
        }

        try:
            response = await client.post(
                url,
                headers={
                    **headers,
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            response.raise_for_status()

        except httpx.HTTPStatusError as exc:
            print(f"\nGENERATION FAILED: HTTP {exc.response.status_code}")
            print("Google API response:")
            print(exc.response.text[:3000])
            sys.exit(1)

        except httpx.RequestError as exc:
            print(f"\nNetwork error: {exc}")
            sys.exit(1)

        result = response.json()

        text = "".join(
            part.get("text", "")
            for candidate in result.get("candidates", [])
            for part in candidate.get("content", {}).get("parts", [])
        )

        if text:
            print("\nSUCCESS: Gemini client works!")
            print(f"Model: {MODEL}")
            print(f"Response: {text}")
        else:
            print("\nRequest succeeded, but no text was returned.")
            print(result)


if __name__ == "__main__":
    asyncio.run(main())