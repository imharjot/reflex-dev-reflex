"""The route decorator and associated variables and functions."""

from __future__ import annotations

import functools
import re
from collections.abc import Callable

from reflex_base import constants


def verify_route_validity(route: str) -> None:
    """Verify if the route is valid, and throw an error if not.

    Args:
        route: The route that need to be checked

    Raises:
        ValueError: If the route is invalid.
    """
    route_parts = route.removeprefix("/").split("/")
    for i, part in enumerate(route_parts):
        if constants.RouteRegex.SLUG.fullmatch(part):
            continue
        if not part.startswith("[") or not part.endswith("]"):
            msg = (
                f"Route part `{part}` is not valid. Reflex only supports "
                "alphabetic characters, underscores, and hyphens in route parts. "
            )
            raise ValueError(msg)
        if part.startswith(("[[...", "[...")):
            if part != constants.RouteRegex.SPLAT_CATCHALL:
                msg = f"Catchall pattern `{part}` is not valid. Only `{constants.RouteRegex.SPLAT_CATCHALL}` is allowed."
                raise ValueError(msg)
            if i != len(route_parts) - 1:
                msg = f"Catchall pattern `{part}` must be at the end of the route."
                raise ValueError(msg)
            continue
        if part.startswith("[["):
            if constants.RouteRegex.OPTIONAL_ARG.fullmatch(part):
                continue
            msg = (
                f"Route part `{part}` with optional argument is not valid. "
                "Reflex only supports optional arguments that start with an alphabetic character or underscore, "
                "followed by alphanumeric characters or underscores."
            )
            raise ValueError(msg)
        if not constants.RouteRegex.ARG.fullmatch(part):
            msg = (
                f"Route part `{part}` with argument is not valid. "
                "Reflex only supports argument names that start with an alphabetic character or underscore, "
                "followed by alphanumeric characters or underscores."
            )
            raise ValueError(msg)


def get_route_args(route: str) -> dict[str, str]:
    """Get the dynamic arguments for the given route.

    Args:
        route: The route to get the arguments for.

    Returns:
        The route arguments.
    """
    args = {}

    def _add_route_arg(arg_name: str, type_: str):
        if arg_name in args:
            msg = (
                f"Arg name `{arg_name}` is used more than once in the route `{route}`."
            )
            raise ValueError(msg)
        args[arg_name] = type_

    # Regex to check for route args.
    argument_regex = constants.RouteRegex.ARG
    optional_argument_regex = constants.RouteRegex.OPTIONAL_ARG

    # Iterate over the route parts and check for route args.
    for part in route.split("/"):
        if part == constants.RouteRegex.SPLAT_CATCHALL:
            _add_route_arg("splat", constants.RouteArgType.LIST)
            break

        optional_argument = optional_argument_regex.match(part)
        if optional_argument:
            _add_route_arg(optional_argument.group(1), constants.RouteArgType.SINGLE)
            continue

        argument = argument_regex.match(part)
        if argument:
            _add_route_arg(argument.group(1), constants.RouteArgType.SINGLE)
            continue

    return args


def replace_brackets_with_keywords(input_string: str) -> str:
    """Replace brackets and everything inside it in a string with a keyword.

    Example:
        >>> replace_brackets_with_keywords("/posts")
        '/posts'
        >>> replace_brackets_with_keywords("/posts/[slug]")
        '/posts/__SINGLE_SEGMENT__'
        >>> replace_brackets_with_keywords("/posts/[slug]/comments")
        '/posts/__SINGLE_SEGMENT__/comments'
        >>> replace_brackets_with_keywords("/posts/[[slug]]")
        '/posts/__DOUBLE_SEGMENT__'
        >>> replace_brackets_with_keywords("/posts/[[...splat]]")
        '/posts/__DOUBLE_CATCHALL_SEGMENT__'

    Args:
        input_string: String to replace.

    Returns:
        new string containing keywords.
    """
    # Replace [<slug>] with __SINGLE_SEGMENT__
    return constants.RouteRegex.ARG.sub(
        constants.RouteRegex.SINGLE_SEGMENT,
        # Replace [[slug]] with __DOUBLE_SEGMENT__
        constants.RouteRegex.OPTIONAL_ARG.sub(
            constants.RouteRegex.DOUBLE_SEGMENT,
            # Replace [[...splat]] with __DOUBLE_CATCHALL_SEGMENT__
            input_string.replace(
                constants.RouteRegex.SPLAT_CATCHALL,
                constants.RouteRegex.DOUBLE_CATCHALL_SEGMENT,
            ),
        ),
    )


def route_specificity(keyworded_route: str) -> tuple[int]:
    """Get the sort key ranking a route with keywords like React Router does.

    The smaller the key, the more specific the route is. React Router scores a
    route by its segment count, plus 10 per static segment and 3 per dynamic
    one, minus 2 for a splat, plus 2 for every route but a splat. The highest
    score matches first, so a static segment outranks a dynamic one wherever
    it sits in the path.

    Args:
        keyworded_route: The route with keywords.

    Returns:
        A one-item tuple holding the negated score.
    """
    index = keyworded_route in ("", constants.PageNames.INDEX_ROUTE)
    segments = ("/" + ("" if index else keyworded_route)).split("/")
    splat = segments[-1] == constants.RouteRegex.DOUBLE_CATCHALL_SEGMENT
    score = len(segments) + (-2 if splat else 2)
    for segment in segments:
        if segment == constants.RouteRegex.DOUBLE_CATCHALL_SEGMENT:
            continue
        if segment in (
            constants.RouteRegex.SINGLE_SEGMENT,
            constants.RouteRegex.DOUBLE_SEGMENT,
        ):
            score += 3
        else:
            score += 10 if segment else 1
    return (-score,)


def get_route_variants(keyworded_route: str) -> list[str]:
    """Expand the optional segments of a route with keywords.

    React Router ranks and matches each combination of an optional segment
    being present or absent as a route of its own.

    Args:
        keyworded_route: The route with keywords.

    Returns:
        The routes with keywords with every optional segment either made
        required or dropped.
    """
    variants = [[]]
    for part in keyworded_route.split("/"):
        if part == constants.RouteRegex.DOUBLE_SEGMENT:
            variants = [
                [*variant, *tail]
                for variant in variants
                for tail in ([constants.RouteRegex.SINGLE_SEGMENT], [])
            ]
        else:
            variants = [[*variant, part] for variant in variants]
    return ["/".join(variant) for variant in variants]


def get_route_regex(keyworded_route: str) -> re.Pattern:
    """Get the regex pattern for a route with keywords.

    Args:
        keyworded_route: The route with keywords.

    Returns:
        A compiled regex pattern for the route.
    """
    if keyworded_route == "index":
        return re.compile(re.escape("/"))
    path_parts = keyworded_route.split("/")
    regex_parts = []
    for part in path_parts:
        if part == constants.RouteRegex.SINGLE_SEGMENT:
            # Match a single segment (/slug)
            regex_parts.append(r"/[^/]+")
        elif part == constants.RouteRegex.DOUBLE_SEGMENT:
            # Match a single optional segment (/slug or nothing)
            regex_parts.append(r"(/[^/]+)?")
        elif part == constants.RouteRegex.DOUBLE_CATCHALL_SEGMENT:
            # The frontend compiles this to React Router's `*`, which matches the
            # route and its descendants only, so the segment separator is required.
            regex_parts.append("(/.*)?")
        else:
            regex_parts.append(re.escape("/" + part))
    # Join the regex parts and compile the regex
    regex_pattern = "".join(regex_parts)
    regex_pattern = f"^{regex_pattern}/?$"
    # React Router matches route paths case-insensitively by default, folding
    # ASCII letters only (its regex has no "u" flag).
    return re.compile(regex_pattern, re.IGNORECASE | re.ASCII)


def get_router(routes: list[str]) -> Callable[[str], str | None]:
    """Get a function that computes the route for a given path.

    Args:
        routes: A list of routes to match against.

    Returns:
        A function that takes a path and returns the first matching route,
        or None if no match is found.
    """
    # Registration order breaks ties, as in React Router.
    ranked_routes = sorted(
        (
            (route_specificity(variant), position, variant, route)
            for position, route in enumerate(routes)
            for variant in get_route_variants(replace_brackets_with_keywords(route))
        )
    )
    regexed_routes = [
        (get_route_regex(variant or constants.PageNames.INDEX_ROUTE), route)
        for _, _, variant, route in ranked_routes
    ]

    @functools.lru_cache(maxsize=4096)
    def get_route(path: str) -> str | None:
        """Get the first route matching a path.

        Memoized per path: matching is a linear regex scan over every route,
        paid on every event otherwise.

        The path must be relative to ``frontend_path``, which is how the
        frontend reports it.

        Args:
            path: The path to match against the routes.

        Returns:
            The first matching route, or None if no match is found.
        """
        path = "/" + path.removeprefix("/").removesuffix("/")
        if path == "/index":
            path = "/"
        for regex, original_route in regexed_routes:
            if regex.fullmatch(path):
                return original_route
        return None

    return get_route
