from __future__ import annotations

import asyncio
import json

from app.database.session import AsyncSessionLocal
from app.services.ai_model_training import maybe_train_candidate


async def main() -> None:
    async with AsyncSessionLocal() as db:
        result = await maybe_train_candidate(db)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    asyncio.run(main())
