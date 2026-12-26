"""
This module login in to TimeTree and converts Timetree events to iCal format.
"""

import logging

from timetree_exporter.api.auth import AuthenticationError, login
from timetree_exporter.api.calendar import TimeTreeCalendar
from timetree_exporter.calendar import Calendar
from timetree_exporter.cli import (
    configure_logging,
    list_labels_and_exit,
    parse_args,
    resolve_email,
    resolve_password,
    resolve_session_id,
)
from timetree_exporter.config import configure_developer_mode
from timetree_exporter.exporter import Exporter

logger = logging.getLogger(__name__)

SESSION_REJECTED_MESSAGE = (
    "Session ID was rejected; it may have expired. Sign in to TimeTree in your "
    "browser again and copy a fresh _session_id cookie."
)


def select_calendar(session_id: str, calendar_code: str):
    """Select a calendar using an authenticated session ID."""
    use_code = bool(calendar_code)
    calendar = TimeTreeCalendar(session_id)
    metadatas = calendar.get_metadata()

    # Filter out deactivated calendars
    metadatas = [metadata for metadata in metadatas if metadata["deactivated_at"] is None]

    if len(metadatas) == 0:
        logger.error("No active calendars found")
        raise ValueError

    if calendar_code:
        # Filter calendars by code
        filtered_metadatas = [
            metadata for metadata in metadatas if metadata["alias_code"] == calendar_code
        ]

        if len(filtered_metadatas) == 0:
            logger.error("No calendars found with the specified codes")
            use_code = False
        else:
            metadata = filtered_metadatas[0]
            print(f"Using calendar: {metadata['name']} (code: {metadata['alias_code']})")
            use_code = True

    if not use_code:
        # Print out the list of calendars for the user to choose from
        for i, metadata in enumerate(metadatas):
            print(
                f"{i + 1}. {metadata['name'] if metadata['name'] else 'Unnamed'} "
                f"(code: {metadata['alias_code']})"
            )

        # Ask the user to choose a calendar
        calendar_num = input("Which Calendar(s) do you want to export? (Default to 1): ") or "1"
        if not calendar_num.isdigit() or not 1 <= int(calendar_num) <= len(metadatas):
            raise ValueError(
                f"Invalid Calendar Number. Must be a number between 1 and {len(metadatas)}"
            )
        idx = int(calendar_num) - 1
        metadata = metadatas[idx]

    return Calendar(calendar, metadata)


def select_public_calendar(calendar_id: str):
    """Select a public calendar by id."""
    if not calendar_id:
        raise ValueError(
            "--public-calendar requires -c/--calendar_code with the public calendar id"
        )
    calendar = TimeTreeCalendar("")
    return Calendar(
        calendar,
        {
            "id": calendar_id,
            "name": f"Public Calendar {calendar_id}",
            "alias_code": calendar_id,
            "public": True,
        },
    )


def main():
    """Main function for the Timetree Exporter."""
    args = parse_args()
    configure_logging(args.verbose)
    configure_developer_mode(args.developer_mode, args.raw_output_dir)

    if args.public_calendar:
        if args.session_id:
            logger.debug("--public-calendar given; ignoring --session-id")
        calendar = select_public_calendar(args.calendar_code)
    else:
        session_id = resolve_session_id(args.session_id, args.email)
        used_session_id = bool(session_id)
        if not session_id:
            email = resolve_email(args.email)
            password = resolve_password()
            session_id = login(email, password)
        try:
            calendar = select_calendar(session_id, args.calendar_code)
        except AuthenticationError as exc:
            if not used_session_id:
                raise
            logger.error(SESSION_REJECTED_MESSAGE)
            raise SystemExit(1) from exc
    exporter = Exporter(
        calendar,
        args.output,
        split_by_label=args.split_by_label,
        include_comments=args.include_comments,
        comments_in_description=args.comments_in_description,
        include_images=args.include_images,
        num_workers=args.num_workers,
    )

    if args.list_labels:
        list_labels_and_exit(calendar)
        return

    exporter.export()


if __name__ == "__main__":
    main()
