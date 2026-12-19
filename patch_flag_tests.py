import io

# 1) test_entry_gate: the 3-opinion rule is the rule when family aggregation is off.
p = 'app/tests/test_entry_gate.py'
s = open(p, encoding='utf-8').read()
old = '''class TestEntryGateThreshold(unittest.TestCase):'''
new = '''class TestEntryGateThreshold(unittest.TestCase):
    """قاعدة «3 آراء من خبراء الموديل» هي القاعدة السارية لما تجميع العائلات مقفول.

    19 ديسمبر 2026: مع الفلاج مفتوح الشرط بقى «عائلتين مختلفتين»، والقاعدة دي
    بتتغطى في test_v094_families.GateFamilyTests. هنا نثبّت الفلاج مقفولاً حتى
    يبقى الاختبار بيثبت القاعدة اللي بيسري عليها، لا قاعدة تانية.
    """

    def setUp(self):
        self._flag = config.FAMILY_AGGREGATION
        config.FAMILY_AGGREGATION = False
        self.addCleanup(lambda: setattr(config, "FAMILY_AGGREGATION", self._flag))'''
assert old in s
s = s.replace(old, new, 1)
if 'from tb import' in s and 'config' not in s.split('from tb import')[1].split('\n')[0]:
    s = s.replace('from tb import engine  # noqa: E402', 'from tb import config, engine  # noqa: E402')
open(p, 'w', encoding='utf-8').write(s)

# 2) test_v089: extension guard is orthogonal to families; use two different families
p = 'app/tests/test_v089.py'
s = open(p, encoding='utf-8').read()
old = '''def opinions(stance, symbol=SYMBOL):
    return {"technical": [advisors.Opinion("technical", symbol, stance, 0.9, "اختبار")],
            "crypto_majors": [advisors.Opinion("crypto_majors", symbol, stance, 0.9, "اختبار")]}'''
new = '''def opinions(stance, symbol=SYMBOL):
    # 19 ديسمبر 2026: خبيران من عائلتين مختلفتين (بنية السعر والارتداد) حتى يصل
    # القرار لحارس التمدد في وضعي تجميع العائلات (مقفول ومفتوح). الحارس نفسه لا
    # علاقة له بالتجميع، وتغيير تركيبة الخبراء لا يغيّر ما يختبره هذا الملف.
    return {"technical": [advisors.Opinion("technical", symbol, stance, 0.9, "اختبار")],
            "meanrev": [advisors.Opinion("meanrev", symbol, stance, 0.9, "اختبار")]}'''
assert old in s
s = s.replace(old, new)
open(p, 'w', encoding='utf-8').write(s)

# 3) test_v091 AllocationPriorityTests: allocation ordering, not families
p = 'app/tests/test_v091_display_consistency.py'
s = open(p, encoding='utf-8').read()
old = '''class AllocationPriorityTests(unittest.TestCase):
    """المساحة تُستهلك بالترتيب: الأعلى درجة أولاً، لا الأبجدي أولاً."""
'''
new = '''class AllocationPriorityTests(unittest.TestCase):
    """المساحة تُستهلك بالترتيب: الأعلى درجة أولاً، لا الأبجدي أولاً.

    19 ديسمبر 2026: الملف ده بيختبر ترتيب التوزيع، مش تجميع العائلات، فبيثبّت
    فلاج العائلات مقفولاً حتى تبقى الدرجات محسوبة بنفس الطريقة في كل الأوضاع.
    """

    def setUp(self):
        self._flag = config.FAMILY_AGGREGATION
        config.FAMILY_AGGREGATION = False
        self.addCleanup(lambda: setattr(config, "FAMILY_AGGREGATION", self._flag))
'''
assert old in s
s = s.replace(old, new)
open(p, 'w', encoding='utf-8').write(s)

# 4) test_v094 FlagOffTests: pin the flag off instead of assuming it
p = 'app/tests/test_v094_families.py'
s = open(p, encoding='utf-8').read()
old = '''class FlagOffTests(unittest.TestCase):
    def test_scores_are_unchanged_when_the_flag_is_off(self):'''
new = '''class FlagOffTests(unittest.TestCase):
    def setUp(self):
        self._flag = config.FAMILY_AGGREGATION
        config.FAMILY_AGGREGATION = False
        self.addCleanup(lambda: setattr(config, "FAMILY_AGGREGATION", self._flag))

    def test_scores_are_unchanged_when_the_flag_is_off(self):'''
assert old in s
s = s.replace(old, new)
open(p, 'w', encoding='utf-8').write(s)
print("ok")
