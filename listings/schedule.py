"""Scheduling of jobs: the hours a master can book, and (below) the data behind the calendar page."""

# First and last start hour, both inclusive. One constant for the schedule form and the day view of the
# calendar, so a time the form accepts can always be shown there.
FIRST_HOUR = 7
LAST_HOUR = 19
HOURS = range(FIRST_HOUR, LAST_HOUR + 1)
