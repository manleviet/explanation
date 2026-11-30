"""DIMACS id allocation: every allocated id must clear every variable the file uses.

The ``c`` catalog can be incomplete — ``p cnf`` may declare more variables and
clauses may use variables no ``c`` line names. Task preparation allocates the
assumption selectors from ``next_available_id`` (after any Tseitin variables of the
negated forms), so an id floor taken from ``len(catalog)`` lands on real variables:
an assumption then doubles as a KB variable and the diagnoses are silently wrong.

The reference is the same clauses with a complete catalog, where ``len(catalog)``
is the highest id and the floor is correct on any code.
"""
from pathlib import Path
from typing import FrozenSet, List, Set

import pytest

from explanation.models.task_preparation import PreparedTask, TaskInput
from explanation.operations.pysat_explanation_builder import PySATDiagnosisBuilder
from explanation.transformations.dimacs_to_diag_pysat import DimacsToDiagPysat

# 1 is the root (B); 1 ∧ (1→3) ∧ (3→4) ∧ (4→¬1) is inconsistent, so dropping any one
# of the three implications is a diagnosis. Variables 5 and 6 only pad the id range.
CLAUSES = ['1 0', '-1 3 0', '-3 4 0', '-4 -1 0', '5 6 0', '-5 2 0']
N_VARS = 6
EXPECTED_DIAGNOSES = {frozenset({'-1 3 0'}), frozenset({'-3 4 0'}), frozenset({'-4 -1 0'})}


def _write_cnf(path: Path, catalog_ids: List[int], declared_vars: int = N_VARS) -> str:
    lines = ([f'c {i} f{i}' for i in catalog_ids]
             + [f'p cnf {declared_vars} {len(CLAUSES)}'] + CLAUSES)
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return str(path)


def _real_variables() -> Set[int]:
    used = {abs(int(lit)) for clause in CLAUSES for lit in clause.split() if lit != '0'}
    return used | set(range(1, N_VARS + 1))


def _diagnoses(prepared: PreparedTask) -> Set[FrozenSet[str]]:
    operation = PySATDiagnosisBuilder.for_diagnosis().build()
    operation.execute(prepared)
    return {frozenset(prepared.describe.get_description(item) for item in diagnosis)
            for diagnosis in operation.get_diagnoses()}


@pytest.mark.parametrize('create_negation', [True, False], ids=['negation', 'no_negation'])
def test_incomplete_catalog_ids_clear_every_real_variable(tmp_path, create_negation):
    incomplete = _write_cnf(tmp_path / 'incomplete.cnf', catalog_ids=[1, 2])
    model = DimacsToDiagPysat(incomplete, create_negation=create_negation).transform()
    prepared = model.prepare_task(TaskInput.fm_diagnosis())
    highest_real = max(_real_variables())

    assert model.next_available_id > highest_real
    negated_vars = {abs(lit) for clauses in model.negated_constraint_map.values()
                    for clause in clauses for lit in clause}
    assert all(var > highest_real for var in negated_vars - _real_variables())
    assert min(prepared.task.assumptions) > highest_real

    assert _diagnoses(prepared) == EXPECTED_DIAGNOSES


@pytest.mark.parametrize('create_negation', [True, False], ids=['negation', 'no_negation'])
def test_incomplete_catalog_diagnoses_match_complete_catalog(tmp_path, create_negation):
    incomplete = _write_cnf(tmp_path / 'incomplete.cnf', catalog_ids=[1, 2])
    complete = _write_cnf(tmp_path / 'complete.cnf', catalog_ids=list(range(1, N_VARS + 1)))

    def diagnoses(path: str) -> Set[FrozenSet[str]]:
        model = DimacsToDiagPysat(path, create_negation=create_negation).transform()
        return _diagnoses(model.prepare_task(TaskInput.fm_diagnosis()))

    assert diagnoses(complete) == EXPECTED_DIAGNOSES
    assert diagnoses(incomplete) == diagnoses(complete)


def test_literals_beyond_declared_count_clear_every_literal(tmp_path):
    # A malformed header: `p cnf 2` and a catalog of 1..2, but clauses use variables up
    # to 6. Neither the header nor the catalog bounds the ids — only the literals do.
    path = _write_cnf(tmp_path / 'undercounted.cnf', catalog_ids=[1, 2], declared_vars=2)
    model = DimacsToDiagPysat(path, create_negation=True).transform()
    prepared = model.prepare_task(TaskInput.fm_diagnosis())
    largest_literal = max(_real_variables())

    assert model.next_available_id > largest_literal
    tseitin_vars = {abs(lit) for clauses in model.negated_constraint_map.values()
                    for clause in clauses for lit in clause} - _real_variables()
    assert all(var > largest_literal for var in tseitin_vars)
    assert min(prepared.task.assumptions) > largest_literal

    assert _diagnoses(prepared) == EXPECTED_DIAGNOSES
