def calculate_average(numbers):
    """Return the mean of numbers, or 0.0 for an empty or missing list."""
    if not numbers:
        return 0.0
    return sum(numbers) / len(numbers)


def get_user_name(user):
    """Return the user's name in upper case, or "" if the user or name is missing."""
    if not user:
        return ""
    name = user.get("name")
    if name is None:
        return ""
    return str(name).upper()
