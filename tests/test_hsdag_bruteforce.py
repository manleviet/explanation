"""Property test: HSDAG results equal brute-force minimal conflicts / diagnoses.

A pure-Python checker defines the KB by an explicit conflict family: an active set
is inconsistent iff it contains one of the conflicts. Over universes of 3–8
constraint ids that makes the ground truth enumerable — the minimal conflicts are
the subset-minimal members of the family and the diagnoses are its minimal hitting
sets — so every labeler driven through HSDAG must reproduce both exactly.

Test cases (KBDiag, QuickXPlainWithTestCases) are modelled as extra ids: a test
case ``t`` fails under ``S`` iff ``S ∪ {t}`` contains a conflict. Every conflict in
the test-case families is tagged with one test case, so ``C`` alone is consistent
and only the test cases expose the faults.

The ``-negtv`` variants add one negated negative test case: an id that is always in
the background (``B ∪ negTV``) and that conflicts may include. Cases where
``negTV ∪ {t}`` is already inconsistent are regenerated — both algorithms return Φ
there by design, so they say nothing about the diagnoses.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from itertools import combinations
from typing import Callable, FrozenSet, List, Optional, Sequence, Set, Tuple

import pytest

from explanation.operations.algorithms.hsdag.hsdag import HSDAG
from explanation.operations.algorithms.hsdag.labeler.fastdiag_labeler import (
    FastDiagLabeler, FastDiagParameters)
from explanation.operations.algorithms.hsdag.labeler.kbdiag_labeler import (
    KBDiagLabeler, KBDiagParameters)
from explanation.operations.algorithms.hsdag.labeler.labeler import IHSLabelable
from explanation.operations.algorithms.hsdag.labeler.quickxplain_labeler import (
    QuickXPlainLabeler, QuickXPlainParameters)
from explanation.operations.algorithms.hsdag.labeler.quickxplain_with_testcases_labeler import (
    QuickXPlainWithTestCasesLabeler, QuickXPlainWithTestCasesParameters)

SEED = 20261102
CASES = 2000
TEST_CASE_BASE = 100  # test-case ids live above every constraint id
NEG_TV_ID = 200  # the negated negative test case, above every test-case id

Family = Set[FrozenSet[int]]


class ConflictFamilyChecker:
    """Exact checker: ``active`` is inconsistent iff it contains a conflict."""

    def __init__(self, conflicts: Sequence[FrozenSet[int]]) -> None:
        self.conflicts = list(conflicts)

    def is_consistent(self, set_c: Sequence[int]) -> bool:
        active = set(set_c)
        return not any(conflict <= active for conflict in self.conflicts)

    def find_model(self, set_c: Sequence[int]) -> Optional[List[int]]:
        return list(set_c) if self.is_consistent(set_c) else None

    def is_consistent_test_cases(self, set_c: Sequence[int], set_tc: Sequence[int],
                                 stop_at_first_violation: bool) -> List:
        failing = []
        for tc in set_tc:
            if not self.is_consistent(list(set_c) + [tc]):
                failing.append(tc)
                if stop_at_first_violation:
                    break
        return failing

    def cleanup(self) -> None:
        pass


@dataclass(frozen=True)
class Case:
    set_c: List[int]
    set_tc: List[int]
    set_neg_tv: List[int]
    conflicts: List[FrozenSet[int]]  # as seen by the checker (test-case/negTV ids included)

    def constraint_family(self) -> Family:
        """Faults restricted to C — what diagnoses must hit."""
        return {conflict - set(self.set_tc) - set(self.set_neg_tv)
                for conflict in self.conflicts}


def generate_case(rng: random.Random, with_test_cases: bool, with_neg_tv: bool) -> Case:
    while True:
        n = rng.randint(3, 8)
        set_c = list(range(1, n + 1))
        rng.shuffle(set_c)
        set_tc = ([TEST_CASE_BASE + i for i in range(rng.randint(1, 2))]
                  if with_test_cases else [])
        set_neg_tv = [NEG_TV_ID] if with_neg_tv else []
        conflicts = []
        for _ in range(rng.randint(1, 4)):
            conflict = set(rng.sample(set_c, rng.randint(1, 3)))
            if with_test_cases:
                conflict.add(rng.choice(set_tc))
            if with_neg_tv and rng.random() < 0.5:
                conflict.add(NEG_TV_ID)
            conflicts.append(frozenset(conflict))
        checker = ConflictFamilyChecker(conflicts)
        if all(checker.is_consistent(set_neg_tv + [tc]) for tc in set_tc):
            return Case(set_c, set_tc, set_neg_tv, conflicts)


def minimal_sets(family: Family) -> Family:
    return {s for s in family if not any(other < s for other in family)}


def minimal_hitting_sets(universe: Sequence[int], family: Family) -> Family:
    found: Family = set()
    for size in range(len(universe) + 1):
        for subset in map(frozenset, combinations(universe, size)):
            if all(subset & conflict for conflict in family) \
                    and not any(hs <= subset for hs in found):
                found.add(subset)
    return found


def build_fastdiag(case: Case, checker: ConflictFamilyChecker) -> IHSLabelable:
    return FastDiagLabeler(checker, FastDiagParameters(case.set_c, []))


def build_quickxplain(case: Case, checker: ConflictFamilyChecker) -> IHSLabelable:
    return QuickXPlainLabeler(checker, QuickXPlainParameters(case.set_c, []))


def build_kbdiag(case: Case, checker: ConflictFamilyChecker) -> IHSLabelable:
    return KBDiagLabeler(checker, 1, KBDiagParameters(
        case.set_c, [], case.set_tc, case.set_neg_tv))


def build_quickxplain_wtc(case: Case, checker: ConflictFamilyChecker) -> IHSLabelable:
    return QuickXPlainWithTestCasesLabeler(checker, QuickXPlainWithTestCasesParameters(
        case.set_c, [], case.set_tc, case.set_neg_tv))


Builder = Callable[[Case, ConflictFamilyChecker], IHSLabelable]
# (id, builder, with_test_cases, with_neg_tv); the id also seeds the case stream
LABELERS: List[Tuple[str, Builder, bool, bool]] = [
    ('fastdiag', build_fastdiag, False, False),
    ('quickxplain', build_quickxplain, False, False),
    ('kbdiag', build_kbdiag, True, False),
    ('quickxplain_with_testcases', build_quickxplain_wtc, True, False),
    ('kbdiag-negtv', build_kbdiag, True, True),
    ('quickxplain_with_testcases-negtv', build_quickxplain_wtc, True, True),
]


def as_family(labels: List[List[int]], name: str, case: Case) -> Family:
    family = {frozenset(label) for label in labels}
    assert len(family) == len(labels), f'{name}: duplicate labels {labels} for {case}'
    return family


@pytest.mark.parametrize('name,build,with_test_cases,with_neg_tv', LABELERS,
                         ids=[l[0] for l in LABELERS])
def test_hsdag_matches_bruteforce(name, build, with_test_cases, with_neg_tv):
    rng = random.Random(f'{SEED}-{name}')
    failures = []
    for _ in range(CASES):
        case = generate_case(rng, with_test_cases, with_neg_tv)
        hsdag = HSDAG(build(case, ConflictFamilyChecker(case.conflicts)))
        hsdag.construct()

        faults = case.constraint_family()
        expected_conflicts = minimal_sets(faults)
        expected_diagnoses = minimal_hitting_sets(case.set_c, faults)
        conflicts = as_family(hsdag.get_conflicts(), name, case)
        diagnoses = as_family(hsdag.get_diagnoses(), name, case)

        if conflicts != expected_conflicts or diagnoses != expected_diagnoses:
            failures.append((case, sorted(map(sorted, conflicts)),
                             sorted(map(sorted, expected_conflicts)),
                             sorted(map(sorted, diagnoses)),
                             sorted(map(sorted, expected_diagnoses))))

    assert not failures, (
        f'{name}: {len(failures)}/{CASES} cases differ from brute force; first: '
        + '; '.join(f'{c} conflicts={gc} expected={ec} diagnoses={gd} expected={ed}'
                    for c, gc, ec, gd, ed in failures[:3]))
