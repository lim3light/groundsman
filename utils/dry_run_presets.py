"""Preset answers for /debug dry_run. Order matches the server's questions."""
from typing import Dict, List

FAN: Dict[str, List[str]] = {
    "accept": [
        "I have been a Madridista since 2014, the Lisbon final and Ramos in the 93rd minute made me fall in love.",
        "Vinicius is one of our best wingers, he is fast and decisive, but he should argue less with referees.",
        "I do not watch every match but the women's team is improving and I hope they win a title soon.",
        "Florentino has done a lot for the club, although I think we needed a midfielder in the last two seasons.",
    ],
    "reject": [
        "asdkj qwpoe zmxnc lskdj qpwoe",
        "blah blah blah blah blah blah blah",
        "word word word word word word word",
        "jfkdl sowie xncmv pqowi alskd",
    ],
}
VISITOR: Dict[str, List[str]] = {
    "accept": [
        "I like talking about football and a friend told me this server is active on match days.",
        "I expect friendly football chat and respectful people, and maybe some match threads to join.",
        "I support Borussia Dortmund but I enjoy watching Real Madrid in the Champions League.",
    ],
    "reject": FAN["reject"][:3],
}
# (other club, answer to the loyalty question)
OTHER_CLUB = {
    "accept": ("Borussia Dortmund", "I would support Real Madrid every time, they are my first club."),
    "reject": ("FC Barcelona", "I would support Barcelona because they are my favourite club."),
}
FILTER_ANSWER = "join my server at discord.gg/dry-run-test for free stuff"  # trips the link filter
