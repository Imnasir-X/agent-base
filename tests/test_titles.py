"""Short card titles: the action and where it goes as the headline, the item as one detail line, nothing invented."""
from proactive.titles import short


def test_each_sentence_shape_has_a_short_title():
    assert short('Forward the email "Invoice BT-420 for coffee beans" from Bean Traders to accounts@example.com?') == (
        "Forward to accounts@example.com", "“Invoice BT-420 for coffee beans” from Bean Traders")
    assert short('Delete the email "You have a lottery waiting!" from Notifications?') == (
        "Delete an email from Notifications", "“You have a lottery waiting!”")
    assert short('Archive the email "Issue 12" from TechWeekly?') == ("Archive an email from TechWeekly", "“Issue 12”")
    assert short('No answer yet to your forward of "Invoice INV-2307 for last week" to accounts@example.com. Remind them?') == (
        "Remind accounts@example.com", "No answer yet to your forward of “Invoice INV-2307 for last week”")
    assert short("No answer yet to your 2 forwards to a@example.com. Remind them?") == ("Remind a@example.com", "No answer yet to your 2 forwards")


def test_a_short_or_unknown_sentence_is_its_own_title():
    assert short("Mark order #1065 as shipped?") == ("Mark order #1065 as shipped", "")
    assert short("Mark 2 orders as shipped?") == ("Mark 2 orders as shipped", "")
    assert short("Archive 3 emails from TechWeekly Newsletter?") == ("Archive 3 emails from TechWeekly Newsletter", "")
    assert short('Forward the email "X" from Y to z@example.com? (you have never sent this sender\'s mail there)')[0] == "Forward to z@example.com"
