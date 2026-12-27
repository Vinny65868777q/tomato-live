import asyncio
import logging

from app.dispatch import process_dispatch_job


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def run_worker():

    logger.info("Dispatch worker started")

    while True:
        try:
            # Process one available dispatch job
            processed = await process_dispatch_job()

            # Wait briefly if the queue has no due jobs
            if not processed:
                await asyncio.sleep(0.25)

        except Exception:
            # Log failures without stopping the worker
            logger.exception("Dispatch processing failed")
            await asyncio.sleep(2)


if __name__ == "__main__":
    asyncio.run(run_worker())