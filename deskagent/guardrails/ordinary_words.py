"""Everyday words that may stay in a sentence that mentions a password or a code.

General English and help-desk words. One missing here is withheld, which may cost a question.
Never add a name, or a word taken from one call's wording.
"""

_WORDS = """
a about absolutely access account actually add after afternoon again ago all allow allowed
almost along already also although always am an and another answer any anymore anyone anything
anyway app appear appears are around arrive arrived as ask asked asking asks at away back bad
be because been before begin being best better big bit both bring brought busy but button buy
by call called caller calling came can can't cannot case change changed changing check choose
click clicked close closed code codes colleague come coming complete completely computer
connect connected continue correct could couldn't couple create created credential credentials
date day dear decided delete deleted department desk did didn't different difficult do does
doesn't doing don't done down earlier early easy either else email employee end enough enter
entered entering error even evening ever every everyone everything exactly example expired
explain fact fail failed failing fails far fast few figure file files finally fine finish
finished first fix fixed follow following for forget forgot forgotten found friday friend from
full gave get gets getting give given giving go going gone good got great group guess had hand
happen happened happening happens hard has have haven't having he hear heard hello help
helpdesk her here hi him his hold hope hour hours how i i'd i'll i'm i've idea if important in
information inside instead into is isn't issue it it's just keep keeps kind knew know laptop
last later latest least leave left less let like link list little live locked log logged login
long longer looked looking looks lost lot made main make making manager many may maybe me mean
means meeting mention mentioned message might mind minute minutes mistake moment monday month
months more morning most move moved much my myself name near nearly need needed needs never
new next nice night no nobody none normal normally not nothing noticed now number of off offer
office often ok okay old on once online only open or other our out outside over own page part
pass passcode passed passphrase password passwords pay perhaps permission person phone piece
pin place plan please possible pretty probably problem project prompt prompts provided push
put question quick quickly quite rang read ready real really reason received recovery
reference refused remember remote remove report request reset resetting rest right ring run
running safe said same saturday saved saw say saying says screen second secret security see
seems seen self send sending sent service set several share shared sharing she short should
show shows sign signed similar simple simply since sit site small so some somebody someone
something somewhere soon sorry sort speak start started starting stay step steps still stop
stopped strange stuck stuff such suddenly sunday supposed sure system talk talking team tell
tells text than thank thanks that that's the their them then there these they they're they've
thing things think this those though through thursday ticket time to today token told tomorrow
too took top totally tried tries try trying tuesday turn turned twice two-step typed unable
under understand unfortunately unlock until up update updated urgent urgently us use used
using usual usually verification very visit wait waiting walk want wanted was wasn't watch way
we website wednesday week weekend weeks weird well went were what what's whatever when
whenever where whether which while who whoever whole why will with without won't wonder
wondering word work worked working works would wouldn't write written wrong year years yes
yesterday yet you your
accepted answers approval approvals approve approved authenticator chasing claimed claiming
contacted details disclosed emailed exit factor fake fault form guy hadnt hasnt hasn't hadn't
multi multifactor
shouldn't shouldnt ins logging man messaged mfa mine news notification notifications odd otp
passcodes phishing phoned phones pop popup pretending progress requested requests scam showed
signing status stole stolen stranger support suspicious taken tech texted unexpected
unknown woman forwarded shall must theyre they're hes he's shes she's
"""
# Recognizers often leave the apostrophe out.
ORDINARY_WORDS = frozenset(_WORDS.split()) | frozenset(_WORDS.replace("'", "").split())
