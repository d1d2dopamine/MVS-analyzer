#!/usr/bin/env python3
"""Historical source integrity regressions; no numerical/native execution."""
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import source_pins as pins


def digest(data):
    return hashlib.sha256(data).hexdigest()


class SourcePinTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root/'validation').mkdir()
        (self.root/'Core').mkdir()
        self.name = 'Core/Revised.cs'
        self.other = 'Core/Untouched.cs'
        self.v2_only = 'Core/V2Only.cs'
        self.prior_only = 'Core/PriorOnly.cs'
        self.round38_only = 'Core/Round38Only.cs'
        self.round42_only = 'Core/Round42Only.cs'
        self.round50_only = 'Infrastructure/CsvImporter.cs'
        self.round50_other = 'MvsAnalyzer.Cli/HeadlessRun.cs'
        self.export_other = 'Infrastructure/OutputExporter.cs'
        (self.root/'Infrastructure').mkdir()
        (self.root/'MvsAnalyzer.Cli').mkdir()
        self.original = {'note': 'Historical immutable anchors', 'sha256': {
            self.name: digest(b'original'), self.other: digest(b'untouched'),
            self.v2_only: digest(b'v2-only-original'),
            self.prior_only: digest(b'prior-only-original'),
            self.round38_only: digest(b'round38-only-original'),
            self.round42_only: digest(b'round42-only-original'),
            self.round50_only: digest(b'round50-only-original'),
            self.round50_other: digest(b'round50-other-original'),
            self.export_other: digest(b'export-other-original')}}
        self.previous = {'note': 'Older explicit review', 'sha256': {self.name: {
            'originalSha256': digest(b'original'), 'sha256': digest(b'previous')}}}
        self.previous['sha256'][self.prior_only] = {
            'originalSha256': digest(b'prior-only-original'), 'sha256': digest(b'prior-only-current')}
        self.reviewed = {'schema': 'mvs-source-pin-revisions/v2', 'stage': 35,
            'note': 'Synthetic review for contract tests, not scientific proof.',
            'historicalManifestSha256': '', 'previousRevisionManifestSha256': '',
            'revisions': {self.name: {'originalSha256': digest(b'original'),
                'previousSha256': digest(b'previous'), 'sha256': digest(b'current'),
                'review': {'completeness': 'complete-retained-chain', 'stages': [25, 35],
                    'reason': 'Synthetic reviewed source transition.',
                    'evidence': ['docs/synthetic-review.md'],
                    'limitation': 'Integrity only; local-owner edits are not prevented.'}}}}
        self.reviewed['revisions'][self.v2_only] = copy.deepcopy(self.reviewed['revisions'][self.name])
        self.reviewed['revisions'][self.v2_only].update({
            'originalSha256': digest(b'v2-only-original'),
            'previousSha256': digest(b'v2-only-original'), 'sha256': digest(b'v2-only-current')})
        self.reviewed['revisions'][self.export_other] = copy.deepcopy(self.reviewed['revisions'][self.name])
        self.reviewed['revisions'][self.export_other].update(
            originalSha256=digest(b'export-other-original'),
            previousSha256=digest(b'export-other-original'), sha256=digest(b'export-other-v2'))
        self.successor = {'schema': 'mvs-source-pin-revisions/v3', 'stage': 36,
            'note': 'Synthetic explicit successor review, not scientific proof.',
            'previousReviewedManifestSha256': '',
            'revisions': {self.name: {'originalSha256': digest(b'original'),
                'previousSha256': digest(b'current'), 'sha256': digest(b'round36'),
                'review': {'completeness': 'complete-retained-chain',
                    'transitionCompleteness': 'complete-reviewed-transition', 'stages': [36],
                    'reason': 'Synthetic fully reviewed successor transition.',
                    'evidence': ['docs/synthetic-successor-review.md'],
                    'limitation': 'Earlier provenance is inherited without new claims.'}}}}
        self.round38 = {'schema': 'mvs-source-pin-revisions/v4', 'stage': 38,
            'note': 'Synthetic Round38 review, not scientific proof.',
            'previousReviewedManifestSha256': '',
            'revisions': {self.round38_only: {
                'originalSha256': digest(b'round38-only-original'),
                'previousSha256': digest(b'round38-only-original'),
                'sha256': digest(b'round38-only-current'),
                'review': {'completeness': 'complete-retained-chain',
                    'transitionCompleteness': 'complete-reviewed-transition', 'stages': [38],
                    'reason': 'Synthetic reviewed transition from an original anchor.',
                    'evidence': ['docs/synthetic-round38-review.md'],
                    'limitation': 'Earlier provenance is inherited without new claims.'}}}}
        self.round42 = copy.deepcopy(self.round38)
        self.round42.update(schema='mvs-source-pin-revisions/v5', stage=42,
                            note='Synthetic Round42 review, not scientific proof.')
        record = self.round42['revisions'].pop(self.round38_only)
        record.update(originalSha256=digest(b'round42-only-original'),
                      previousSha256=digest(b'round42-only-original'),
                      sha256=digest(b'round42-only-current'))
        record['review']['stages'] = [42]
        self.round42['revisions'][self.round42_only] = record
        self.round50 = copy.deepcopy(self.round42)
        self.round50.update(schema='mvs-source-pin-revisions/v6', stage=50,
                            note='Synthetic Stage50 review, not scientific proof.')
        record50 = self.round50['revisions'].pop(self.round42_only)
        record50.update(originalSha256=digest(b'round50-only-original'),
                        previousSha256=digest(b'round50-only-original'),
                        sha256=digest(b'round50-only-current'))
        record50['review']['stages'] = [50]
        self.round50['revisions'][self.round50_only] = record50
        record_other = copy.deepcopy(record50)
        record_other.update(originalSha256=digest(b'round50-other-original'),
                            previousSha256=digest(b'round50-other-original'),
                            sha256=digest(b'round50-other-current'))
        self.round50['revisions'][self.round50_other] = record_other
        self.boundary = {'schema': 'mvs-source-pin-revisions/v7', 'note': 'Synthetic reviewed CLI boundary revision.',
                         'previousReviewedManifestSha256': '', 'revisions': {}}
        for name, item in self.round50['revisions'].items():
            record = copy.deepcopy(item)
            current = ('boundary-fixed:' + name).encode()
            record.update(previousSha256=item['sha256'], sha256=digest(current))
            del record['review']['stages']
            self.boundary['revisions'][name] = record
            (self.root/name).write_bytes(current)
        header_record = copy.deepcopy(self.boundary['revisions'][self.round50_only])
        header_record.update(previousSha256=header_record['sha256'], sha256=digest(b'csv-header-fixed'))
        self.header = {'schema': 'mvs-source-pin-revisions/v8', 'note': 'Synthetic reviewed CSV header revision.',
                       'previousReviewedManifestSha256': '', 'revisions': {self.round50_only: header_record}}
        self.export = {'schema': 'mvs-source-pin-revisions/v9', 'note': 'Synthetic reviewed analysis export revision.',
                       'previousReviewedManifestSha256': '', 'revisions': {}}
        for name, old in ((self.round50_other, self.boundary), (self.export_other, self.reviewed)):
            record = copy.deepcopy(old['revisions'][name])
            current = ('export-fixed:' + name).encode()
            record.update(previousSha256=record['sha256'], sha256=digest(current))
            record['review'].pop('stages', None)
            record['review']['transitionCompleteness'] = 'complete-reviewed-transition'
            self.export['revisions'][name] = record
            (self.root/name).write_bytes(current)
        job_record = copy.deepcopy(self.export['revisions'][self.round50_other])
        current = b'cli-job-fixed'
        job_record.update(previousSha256=job_record['sha256'], sha256=digest(current))
        self.jobs = {'schema': 'mvs-source-pin-revisions/v10', 'note': 'Synthetic reviewed CLI job validation.',
                     'previousReviewedManifestSha256': '', 'revisions': {self.round50_other: job_record}}
        (self.root/self.round50_other).write_bytes(current)
        self.unit_names = ('Core/AnalysisEngine.cs', 'Core/MelsmAnalysis.cs')
        self.units = {'schema': 'mvs-source-pin-revisions/v11', 'note': 'Synthetic reviewed unit validation.',
                      'previousReviewedManifestSha256': '', 'revisions': {}}
        for name in self.unit_names:
            original = digest(('original:' + name).encode())
            self.original['sha256'][name] = original
            record = copy.deepcopy(self.reviewed['revisions'][self.v2_only])
            record.update(originalSha256=original, previousSha256=original,
                          sha256=digest(('reviewed:' + name).encode()))
            self.reviewed['revisions'][name] = record
            record = copy.deepcopy(record)
            current = ('units-fixed:' + name).encode()
            record.update(previousSha256=record['sha256'], sha256=digest(current))
            record['review'].pop('stages')
            record['review']['transitionCompleteness'] = 'complete-reviewed-transition'
            self.units['revisions'][name] = record
            (self.root/name).write_bytes(current)
        (self.root/self.round50_only).write_bytes(b'csv-header-fixed')
        (self.root/self.round42_only).write_bytes(b'round42-only-current')
        (self.root/self.prior_only).write_bytes(b'prior-only-current')
        (self.root/self.round38_only).write_bytes(b'round38-only-current')
        (self.root/self.name).write_bytes(b'round36')
        (self.root/self.other).write_bytes(b'untouched')
        (self.root/self.v2_only).write_bytes(b'v2-only-current')
        self.write_all()
        self.patch = patch.object(pins, 'ROOT', self.root)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def write(self, name, value):
        (self.root/'validation'/name).write_text(json.dumps(value, indent=2)+'\n')

    def write_all(self):
        self.write('ui-patch-baseline.json', self.original)
        self.write('checkpoint-source-baseline.json', self.previous)
        self.reviewed['historicalManifestSha256'] = digest((self.root/'validation/ui-patch-baseline.json').read_bytes())
        self.reviewed['previousRevisionManifestSha256'] = digest((self.root/'validation/checkpoint-source-baseline.json').read_bytes())
        self.write('source-pin-revisions-v2.json', self.reviewed)
        self.successor['previousReviewedManifestSha256'] = digest((self.root/'validation/source-pin-revisions-v2.json').read_bytes())
        self.write('source-pin-revisions-v3.json', self.successor)
        self.round38['previousReviewedManifestSha256'] = digest((self.root/'validation/source-pin-revisions-v3.json').read_bytes())
        self.write('source-pin-revisions-v4.json', self.round38)
        self.round42['previousReviewedManifestSha256'] = digest((self.root/'validation/source-pin-revisions-v4.json').read_bytes())
        self.write('source-pin-revisions-v5.json', self.round42)
        self.round50['previousReviewedManifestSha256'] = digest((self.root/'validation/source-pin-revisions-v5.json').read_bytes())
        self.write('source-pin-revisions-v6.json', self.round50)
        self.boundary['previousReviewedManifestSha256'] = digest((self.root/'validation/source-pin-revisions-v6.json').read_bytes())
        self.write('source-pin-revisions-v7.json', self.boundary)
        self.header['previousReviewedManifestSha256'] = digest((self.root/'validation/source-pin-revisions-v7.json').read_bytes())
        self.write('source-pin-revisions-v8.json', self.header)
        self.export['previousReviewedManifestSha256'] = digest((self.root/'validation/source-pin-revisions-v8.json').read_bytes())
        self.write('source-pin-revisions-v9.json', self.export)
        self.jobs['previousReviewedManifestSha256'] = digest((self.root/'validation/source-pin-revisions-v9.json').read_bytes())
        self.write('source-pin-revisions-v10.json', self.jobs)
        self.units['previousReviewedManifestSha256'] = digest((self.root/'validation/source-pin-revisions-v10.json').read_bytes())
        self.write('source-pin-revisions-v11.json', self.units)

    def test_unit_successor_binds_exact_job_manifest(self):
        manifest = self.root/'validation/source-pin-revisions-v10.json'
        manifest.write_bytes(manifest.read_bytes() + b' ')
        with self.assertRaisesRegex(pins.SourcePinError, 'Reviewed v10 manifest bytes changed'):
            self.resolve(self.unit_names[0])

    def test_unit_successor_cannot_change_other_pins(self):
        self.units['revisions'][self.other] = self.units['revisions'][self.unit_names[0]]
        self.write_all()
        with self.assertRaisesRegex(pins.SourcePinError, 'Unexpected unit validation review scope'):
            self.resolve(self.other)

    def test_unit_successor_cannot_restore_an_old_check(self):
        name = self.unit_names[0]
        self.units['revisions'][name]['sha256'] = self.reviewed['revisions'][name]['sha256']
        self.write_all()
        with self.assertRaisesRegex(pins.SourcePinError, 'Unit validation revision reuses historical source'):
            self.resolve(name)

    def test_job_successor_binds_exact_export_manifest(self):
        manifest = self.root/'validation/source-pin-revisions-v9.json'
        manifest.write_bytes(manifest.read_bytes() + b' ')
        with self.assertRaisesRegex(pins.SourcePinError, 'Reviewed v9 manifest bytes changed'):
            self.resolve(self.round50_other)

    def test_job_successor_cannot_change_other_pins(self):
        self.jobs['revisions'][self.other] = self.jobs['revisions'][self.round50_other]
        self.write_all()
        with self.assertRaisesRegex(pins.SourcePinError, 'Unexpected CLI job review scope'):
            self.resolve(self.other)

    def test_job_successor_cannot_restore_an_old_cli(self):
        self.jobs['revisions'][self.round50_other]['sha256'] = self.boundary['revisions'][self.round50_other]['sha256']
        self.write_all()
        with self.assertRaisesRegex(pins.SourcePinError, 'CLI job revision reuses historical source'):
            self.resolve(self.round50_other)

    def test_export_successor_binds_exact_header_manifest(self):
        manifest = self.root/'validation/source-pin-revisions-v8.json'
        manifest.write_bytes(manifest.read_bytes() + b' ')
        with self.assertRaisesRegex(pins.SourcePinError, 'Reviewed v8 manifest bytes changed'):
            self.resolve(self.export_other)

    def test_export_successor_cannot_change_other_pins(self):
        self.export['revisions'][self.other] = self.export['revisions'][self.export_other]
        self.write_all()
        with self.assertRaisesRegex(pins.SourcePinError, 'Unexpected analysis export review scope'):
            self.resolve(self.other)

    def test_export_successor_requires_both_reviews(self):
        del self.export['revisions'][self.export_other]
        self.write_all()
        with self.assertRaisesRegex(pins.SourcePinError, 'Unexpected analysis export review scope'):
            self.resolve(self.other)

    def test_export_successor_cannot_return_to_old_metadata(self):
        for name, old in ((self.round50_other, self.round50), (self.export_other, self.reviewed)):
            with self.subTest(source=name):
                current = self.export['revisions'][name]['sha256']
                self.export['revisions'][name]['sha256'] = old['revisions'][name]['sha256']
                self.write_all()
                with self.assertRaisesRegex(pins.SourcePinError, 'Analysis export revision reuses historical source'):
                    self.resolve(name)
                self.export['revisions'][name]['sha256'] = current

    def test_header_successor_binds_exact_boundary_manifest(self):
        manifest = self.root/'validation/source-pin-revisions-v7.json'
        manifest.write_bytes(manifest.read_bytes() + b' ')
        with self.assertRaisesRegex(pins.SourcePinError, 'Reviewed v7 manifest bytes changed'):
            self.resolve(self.round50_only)

    def test_header_successor_cannot_change_other_pins(self):
        self.header['revisions'][self.other] = self.header['revisions'][self.round50_only]
        self.write_all()
        with self.assertRaisesRegex(pins.SourcePinError, 'Unexpected CSV header review scope'):
            self.resolve(self.other)

    def test_header_successor_cannot_return_to_old_importer(self):
        for old in (self.boundary, self.round50):
            with self.subTest(schema=old['schema']):
                self.header['revisions'][self.round50_only]['sha256'] = old['revisions'][self.round50_only]['sha256']
                self.write_all()
                with self.assertRaisesRegex(pins.SourcePinError, 'CSV header revision reuses historical source'):
                    self.resolve(self.round50_only)

    def test_boundary_successor_binds_exact_prior_manifest(self):
        manifest = self.root/'validation/source-pin-revisions-v6.json'
        manifest.write_bytes(manifest.read_bytes() + b' ')
        with self.assertRaisesRegex(pins.SourcePinError, 'Reviewed v6 manifest bytes changed'):
            self.resolve(self.round50_only)

    def test_boundary_successor_rejects_reuse_of_stage50_hash(self):
        for name in (self.round50_only, self.round50_other):
            with self.subTest(source=name):
                item = self.boundary['revisions'][name]
                current = item['sha256']
                try:
                    item['sha256'] = item['previousSha256']
                    self.write_all()
                    with self.assertRaisesRegex(pins.SourcePinError, 'CLI boundary revision reuses historical source'):
                        self.resolve(name)
                finally:
                    item['sha256'] = current

    def test_boundary_successor_cannot_change_other_pins(self):
        self.boundary['revisions'][self.other] = self.boundary['revisions'][self.round50_only]
        self.write_all()
        with self.assertRaisesRegex(pins.SourcePinError, 'Unexpected CLI boundary review scope'):
            self.resolve(self.other)

    def test_boundary_successor_requires_both_reviews(self):
        del self.boundary['revisions'][self.round50_other]
        self.write_all()
        with self.assertRaisesRegex(pins.SourcePinError, 'Unexpected CLI boundary review scope'):
            self.resolve(self.round50_only)

    def resolve(self, name=None):
        name = name or self.name
        return pins.expected_source_hash(name, self.original['sha256'][name])

    def check_sources(self):
        for name, anchor in self.original['sha256'].items():
            self.assertEqual(digest((self.root/name).read_bytes()), pins.expected_source_hash(name, anchor))

    def test_valid_layers_and_unchanged_source(self):
        self.check_sources()
        self.assertEqual(self.resolve(), digest(b'round36'))
        self.assertEqual(self.resolve(self.other), digest(b'untouched'))
        self.assertEqual(self.resolve(self.v2_only), digest(b'v2-only-current'))

    def test_modified_revised_source_fails_consumer_contract(self):
        (self.root/self.name).write_bytes(b'unreviewed drift')
        with self.assertRaises(AssertionError): self.check_sources()

    def test_modified_untouched_source_fails_consumer_contract(self):
        (self.root/self.other).write_bytes(b'unreviewed drift')
        with self.assertRaises(AssertionError): self.check_sources()

    def test_modified_v2_only_source_fails_consumer_contract(self):
        (self.root/self.v2_only).write_bytes(b'unreviewed v2 drift')
        with self.assertRaises(AssertionError): self.check_sources()

    def test_expected_hash_is_not_derived_from_live_source(self):
        (self.root/self.name).unlink()
        self.assertEqual(self.resolve(), digest(b'round36'))
        with self.assertRaises(FileNotFoundError): self.check_sources()

    def test_missing_each_manifest_fails_closed(self):
        for name in ('ui-patch-baseline.json', 'checkpoint-source-baseline.json',
                     'source-pin-revisions-v2.json', 'source-pin-revisions-v3.json',
                     'source-pin-revisions-v4.json', 'source-pin-revisions-v5.json'):
            with self.subTest(name=name):
                p=self.root/'validation'/name; raw=p.read_bytes(); p.unlink()
                with self.assertRaises(pins.SourcePinError): self.resolve()
                p.write_bytes(raw)

    def test_duplicate_keys_in_each_manifest_are_rejected(self):
        for name in ('ui-patch-baseline.json', 'checkpoint-source-baseline.json',
                     'source-pin-revisions-v2.json', 'source-pin-revisions-v3.json',
                     'source-pin-revisions-v4.json', 'source-pin-revisions-v5.json'):
            with self.subTest(name=name):
                p=self.root/'validation'/name; raw=p.read_bytes()
                p.write_bytes(b'{"duplicate":1,"duplicate":2}')
                with self.assertRaisesRegex(pins.SourcePinError, 'Duplicate'): self.resolve()
                p.write_bytes(raw)

    def test_malformed_json_encoding_and_root_are_rejected(self):
        for name in ('source-pin-revisions-v2.json', 'source-pin-revisions-v3.json',
                     'source-pin-revisions-v4.json', 'source-pin-revisions-v5.json'):
            p=self.root/'validation'/name; original=p.read_bytes()
            for raw in (b'{', b'\xff', b'[]', b'{"x":NaN}', b'null'):
                with self.subTest(name=name, raw=raw):
                    p.write_bytes(raw)
                    with self.assertRaises(pins.SourcePinError): self.resolve()
            p.write_bytes(original)

    def test_wrong_caller_original_anchor_rejected(self):
        with self.assertRaises(pins.SourcePinError): pins.expected_source_hash(self.name, digest(b'current'))

    def test_unknown_requested_path_rejected(self):
        with self.assertRaises(pins.SourcePinError): pins.expected_source_hash('Core/New.cs', 'a'*64)

    def test_noncanonical_unknown_review_paths_rejected(self):
        for name in ('.', 'Core/\x00.cs', 'Core/\n.cs', 'Core/\x7f.cs', '../Core/Revised.cs', '/Core/Revised.cs', 'Core/./Revised.cs', 'Core//Revised.cs',
                     r'Core\Revised.cs', 'C:Revised.cs', 'Core/New.cs'):
            with self.subTest(name=name):
                value=copy.deepcopy(self.reviewed);value['revisions'][name]=value['revisions'].pop(self.name)
                self.write('source-pin-revisions-v2.json',value)
                with self.assertRaisesRegex(pins.SourcePinError, 'source path|reviewed source'): self.resolve(self.other)

    def test_all_entries_validated_before_resolving_untouched_source(self):
        self.reviewed['revisions'][self.name]['sha256']='not-a-digest'
        self.write_all()
        with self.assertRaisesRegex(pins.SourcePinError, 'Invalid SHA256'): self.resolve(self.other)

    def test_malformed_hashes_rejected(self):
        for value in ('A'*64, 'a'*63, 'a'*65, None, 123, True):
            for field in ('originalSha256','previousSha256','sha256'):
                with self.subTest(value=value,field=field):
                    item=copy.deepcopy(self.reviewed);item['revisions'][self.name][field]=value
                    self.write('source-pin-revisions-v2.json',item)
                    with self.assertRaisesRegex(pins.SourcePinError, 'Invalid SHA256'): self.resolve()

    def test_broken_previous_or_original_chain_rejected(self):
        for field in ('originalSha256','previousSha256'):
            item=copy.deepcopy(self.reviewed);item['revisions'][self.name][field]='f'*64
            self.write('source-pin-revisions-v2.json',item)
            with self.assertRaisesRegex(pins.SourcePinError, 'Reviewed original anchor mismatch|Broken prior revision chain'): self.resolve()

    def test_prior_layer_original_mismatch_rejected(self):
        self.previous['sha256'][self.name]['originalSha256']='f'*64
        self.write_all()
        with self.assertRaisesRegex(pins.SourcePinError, 'Prior original anchor mismatch'): self.resolve()

    def test_unknown_prior_revision_rejected(self):
        self.previous['sha256']['Core/New.cs']=self.previous['sha256'][self.name]
        self.write_all()
        with self.assertRaisesRegex(pins.SourcePinError, 'Unknown prior revision'): self.resolve()

    def test_historical_bytes_cannot_be_silently_rewritten(self):
        for name in ('ui-patch-baseline.json','checkpoint-source-baseline.json'):
            p=self.root/'validation'/name;raw=p.read_bytes();p.write_bytes(raw+b' ')
            with self.assertRaisesRegex(pins.SourcePinError,'Historical manifest bytes changed'):self.resolve()
            p.write_bytes(raw)

    def test_missing_or_unexpected_review_fields_rejected(self):
        errors={'missing':'Unexpected reviewed entry fields', 'extra':'Unexpected reviewed manifest fields',
                'empty':'Missing reviewed revisions', 'stage':'Unsupported reviewed manifest version',
                'schema':'Unsupported reviewed manifest version', 'redundant':'Redundant reviewed revision'}
        for mutation in ('missing','extra','empty','stage','schema','redundant'):
            value=copy.deepcopy(self.reviewed)
            if mutation=='missing':del value['revisions'][self.name]['review']
            if mutation=='extra':value['extra']='unknown'
            if mutation=='empty':value['revisions']={}
            if mutation=='stage':value['stage']=True
            if mutation=='schema':value['schema']='other/v2'
            if mutation=='redundant':value['revisions'][self.name]['sha256']=digest(b'previous')
            self.write('source-pin-revisions-v2.json',value)
            with self.subTest(mutation=mutation),self.assertRaisesRegex(pins.SourcePinError,errors[mutation]):self.resolve()

    def test_missing_malformed_review_evidence_rejected(self):
        changes={'completeness':'invented-proof','stages':[True],'reason':'','evidence':[],'limitation':''}
        errors={'completeness':'Unknown provenance completeness', 'stages':'Invalid review stages',
                'reason':'Missing review reason', 'evidence':'Missing review evidence',
                'limitation':'Missing review limitation'}
        for field,value in changes.items():
            item=copy.deepcopy(self.reviewed);item['revisions'][self.name]['review'][field]=value
            self.write('source-pin-revisions-v2.json',item)
            with self.subTest(field=field),self.assertRaisesRegex(pins.SourcePinError,errors[field]):self.resolve()

    def test_gap_label_is_explicitly_supported_without_claiming_full_history(self):
        self.reviewed['revisions'][self.name]['review']['completeness']='reviewed-current-with-historical-gap'
        self.reviewed['revisions'][self.name]['review']['limitation']='Exact earlier transition bytes are unavailable.'
        self.successor['revisions'][self.name]['review']['completeness']='reviewed-current-with-historical-gap'
        self.write_all();self.check_sources()

    def test_v3_hash_is_bound_to_exact_v2_bytes(self):
        p=self.root/'validation/source-pin-revisions-v2.json'
        p.write_bytes(p.read_bytes()+b' ')
        with self.assertRaisesRegex(pins.SourcePinError, 'Reviewed v2 manifest bytes changed'):
            self.resolve(self.other)

    def test_v3_wrong_v2_manifest_hash_rejected(self):
        self.successor['previousReviewedManifestSha256']='f'*64
        self.write('source-pin-revisions-v3.json',self.successor)
        with self.assertRaisesRegex(pins.SourcePinError, 'Reviewed v2 manifest bytes changed'):
            self.resolve()

    def test_v3_previous_hash_must_be_effective_v2_hash(self):
        for value in (digest(b'original'), digest(b'previous'), 'f'*64):
            with self.subTest(value=value):
                item=copy.deepcopy(self.successor)
                item['revisions'][self.name]['previousSha256']=value
                self.write('source-pin-revisions-v3.json',item)
                with self.assertRaisesRegex(pins.SourcePinError, 'Broken successor revision chain'):
                    self.resolve()

    def test_v3_original_hash_must_preserve_original_anchor(self):
        self.successor['revisions'][self.name]['originalSha256']=digest(b'current')
        self.write('source-pin-revisions-v3.json',self.successor)
        with self.assertRaisesRegex(pins.SourcePinError, 'Successor original anchor mismatch'):
            self.resolve()

    def test_v3_redundant_revision_rejected(self):
        self.successor['revisions'][self.name]['sha256']=digest(b'current')
        self.write('source-pin-revisions-v3.json',self.successor)
        with self.assertRaisesRegex(pins.SourcePinError, 'Redundant successor revision'):
            self.resolve()

    def test_v3_cannot_silently_fall_back_to_v2_source(self):
        (self.root/self.name).write_bytes(b'current')
        self.assertEqual(self.resolve(),digest(b'round36'))
        with self.assertRaises(AssertionError): self.check_sources()

    def test_v3_all_entries_checked_when_resolving_untouched_source(self):
        self.successor['revisions'][self.name]['sha256']='invalid'
        self.write('source-pin-revisions-v3.json',self.successor)
        with self.assertRaisesRegex(pins.SourcePinError, 'Invalid SHA256'):
            self.resolve(self.other)

    def test_v3_malformed_hashes_rejected(self):
        for value in ('A'*64, 'a'*63, 'a'*65, '', None, 123, True, [], {}):
            for field in ('originalSha256','previousSha256','sha256','previousReviewedManifestSha256'):
                with self.subTest(value=value,field=field):
                    item=copy.deepcopy(self.successor)
                    target=item if field=='previousReviewedManifestSha256' else item['revisions'][self.name]
                    target[field]=value
                    self.write('source-pin-revisions-v3.json',item)
                    with self.assertRaisesRegex(pins.SourcePinError,'Invalid SHA256'): self.resolve()

    def test_v3_noncanonical_unknown_or_unreviewed_paths_rejected(self):
        for name in ('.', 'Core/\x00.cs', 'Core/\n.cs', 'Core/\x7f.cs', '../Core/Revised.cs',
                     '/Core/Revised.cs', 'Core/./Revised.cs', 'Core//Revised.cs',
                     r'Core\Revised.cs', 'C:Revised.cs', 'Core/New.cs', self.other):
            with self.subTest(name=name):
                item=copy.deepcopy(self.successor)
                item['revisions'][name]=item['revisions'].pop(self.name)
                self.write('source-pin-revisions-v3.json',item)
                with self.assertRaisesRegex(pins.SourcePinError,'source path|successor source'):
                    self.resolve(self.other)

    def test_v3_missing_and_extra_fields_rejected_at_every_level(self):
        for level in ('manifest','entry','review'):
            original=self.successor if level=='manifest' else self.successor['revisions'][self.name]
            if level=='review': original=original['review']
            for field in list(original)+['extra']:
                with self.subTest(level=level,field=field):
                    item=copy.deepcopy(self.successor)
                    target=item if level=='manifest' else item['revisions'][self.name]
                    if level=='review': target=target['review']
                    if field=='extra': target[field]='unrecognized'
                    else: del target[field]
                    self.write('source-pin-revisions-v3.json',item)
                    with self.assertRaisesRegex(pins.SourcePinError,'successor .*fields|structured successor review'):
                        self.resolve()

    def test_v3_malformed_manifest_schema_stage_scope_and_revisions_rejected(self):
        changes={'schema':['mvs-source-pin-revisions/v2',None], 'stage':[35,37,True,36.0,'36'],
                 'note':['',' ',None,[]], 'revisions':[{},[],None]}
        for field,values in changes.items():
            for value in values:
                with self.subTest(field=field,value=value):
                    item=copy.deepcopy(self.successor);item[field]=value
                    self.write('source-pin-revisions-v3.json',item)
                    with self.assertRaises(pins.SourcePinError): self.resolve()

    def test_v3_malformed_entry_and_review_objects_rejected(self):
        for value in (None,[],False,'reviewed'):
            for target in ('entry','review'):
                with self.subTest(value=value,target=target):
                    item=copy.deepcopy(self.successor)
                    if target=='entry': item['revisions'][self.name]=value
                    else: item['revisions'][self.name]['review']=value
                    self.write('source-pin-revisions-v3.json',item)
                    with self.assertRaises(pins.SourcePinError): self.resolve()

    def test_v3_missing_or_malformed_review_data_rejected(self):
        changes={'completeness':['invented-proof',None],
                 'transitionCompleteness':['reviewed-current-with-historical-gap','',None],
                 'stages':[[],[35],[37],[36,36],[True],[36.0],36,None],
                 'reason':['',' ',None,[]], 'limitation':['',' ',None,[]],
                 'evidence':[[],None,'docs/review.md',['docs/review.md','docs/review.md'],
                             ['../review.md'],['/review.md'],['docs/./review.md'],
                             ['docs//review.md'],['docs\\review.md'],['docs/\nreview.md'],[None],[{}]]}
        for field,values in changes.items():
            for value in values:
                with self.subTest(field=field,value=value):
                    item=copy.deepcopy(self.successor);item['revisions'][self.name]['review'][field]=value
                    self.write('source-pin-revisions-v3.json',item)
                    with self.assertRaises(pins.SourcePinError): self.resolve()

    def test_v3_cannot_erase_v2_historical_gap(self):
        self.reviewed['revisions'][self.name]['review']['completeness']='reviewed-current-with-historical-gap'
        self.write_all()
        with self.assertRaisesRegex(pins.SourcePinError,'Successor historical completeness changed'):
            self.resolve()

    def test_v3_nested_duplicate_keys_rejected(self):
        original=json.dumps(self.successor)
        for key,value in (('sha256',digest(b'round36')),('transitionCompleteness','complete-reviewed-transition')):
            field=json.dumps(key)+': '+json.dumps(value)
            raw=original.replace(field,field+', '+field,1)
            with self.subTest(key=key):
                (self.root/'validation/source-pin-revisions-v3.json').write_text(raw)
                with self.assertRaisesRegex(pins.SourcePinError,'Duplicate manifest key'):
                    self.resolve()

    def test_optimized_python_cannot_disable_contract(self):
        self.reviewed['revisions'][self.name]['previousSha256']='f'*64;self.write_all()
        code="import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); import source_pins as p; p.ROOT=Path(sys.argv[2]);\ntry: p.expected_source_hash(sys.argv[3],sys.argv[4])\nexcept p.SourcePinError: print('rejected')\nelse: raise SystemExit('invalid manifest accepted')"
        result=subprocess.run([sys.executable,'-O','-c',code,str(Path(pins.__file__).parent),str(self.root),self.name,self.original['sha256'][self.name]],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr);self.assertEqual(result.stdout.strip(),'rejected')

    def test_optimized_python_cannot_disable_v3_contract(self):
        self.successor['revisions'][self.name]['previousSha256']='f'*64;self.write_all()
        code="import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); import source_pins as p; p.ROOT=Path(sys.argv[2]);\ntry: p.expected_source_hash(sys.argv[3],sys.argv[4])\nexcept p.SourcePinError as e: print(e)\nelse: raise SystemExit('invalid v3 manifest accepted')"
        result=subprocess.run([sys.executable,'-O','-c',code,str(Path(pins.__file__).parent),str(self.root),self.name,self.original['sha256'][self.name]],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('Broken successor revision chain',result.stdout)


    def round38_transition(self, name, previous, current=b'new-round38-source'):
        item=copy.deepcopy(self.round38['revisions'][self.round38_only])
        item['originalSha256']=self.original['sha256'][name]
        item['previousSha256']=previous
        item['sha256']=digest(current)
        old=self.successor['revisions'].get(name,self.reviewed['revisions'].get(name))
        if old is not None:
            item['review']['completeness']=old['review']['completeness']
        self.round38['revisions'][name]=item
        (self.root/name).write_bytes(current)
        self.write_all()

    def test_v4_transitions_from_original_checkpoint_v2_and_v3(self):
        cases=((self.other,digest(b'untouched')),
               (self.prior_only,digest(b'prior-only-current')),
               (self.v2_only,digest(b'v2-only-current')),
               (self.name,digest(b'round36')))
        for name,previous in cases:
            with self.subTest(source=name):
                content=('round38 '+name).encode()
                self.round38_transition(name,previous,content)
                self.assertEqual(self.resolve(name),digest(content))
                self.check_sources()

    def test_v4_previous_hash_must_be_effective_for_each_retained_layer(self):
        cases=((self.other,digest(b'untouched'),[digest(b'original')]),
               (self.prior_only,digest(b'prior-only-current'),[digest(b'prior-only-original')]),
               (self.v2_only,digest(b'v2-only-current'),[digest(b'v2-only-original')]),
               (self.name,digest(b'round36'),[digest(b'original'),digest(b'previous'),digest(b'current')]))
        for name,previous,wrong in cases:
            self.round38_transition(name,previous)
            for value in wrong+['f'*64]:
                with self.subTest(source=name,wrong=value):
                    item=copy.deepcopy(self.round38)
                    item['revisions'][name]['previousSha256']=value
                    self.write('source-pin-revisions-v4.json',item)
                    with self.assertRaisesRegex(pins.SourcePinError,'Broken Round38 revision chain'):
                        self.resolve(self.round38_only)
            self.write_all()

    def test_v4_expected_hash_is_not_derived_from_live_source(self):
        (self.root/self.round38_only).unlink()
        self.assertEqual(self.resolve(self.round38_only),digest(b'round38-only-current'))
        with self.assertRaises(FileNotFoundError): self.check_sources()

    def test_v4_drift_and_rollback_fail_consumer_contract(self):
        for content in (b'unreviewed round38 drift',b'round38-only-original'):
            with self.subTest(content=content):
                (self.root/self.round38_only).write_bytes(content)
                self.assertEqual(self.resolve(self.round38_only),digest(b'round38-only-current'))
                with self.assertRaises(AssertionError): self.check_sources()

    def test_v4_hash_is_bound_to_exact_v3_bytes(self):
        p=self.root/'validation/source-pin-revisions-v3.json'
        p.write_bytes(p.read_bytes()+b' ')
        with self.assertRaisesRegex(pins.SourcePinError,'Reviewed v3 manifest bytes changed'):
            self.resolve(self.other)

    def test_v4_wrong_v3_manifest_hash_rejected(self):
        self.round38['previousReviewedManifestSha256']='f'*64
        self.write('source-pin-revisions-v4.json',self.round38)
        with self.assertRaisesRegex(pins.SourcePinError,'Reviewed v3 manifest bytes changed'):
            self.resolve()

    def test_v4_original_hash_must_preserve_original_anchor(self):
        self.round38['revisions'][self.round38_only]['originalSha256']=digest(b'round38-only-current')
        self.write('source-pin-revisions-v4.json',self.round38)
        with self.assertRaisesRegex(pins.SourcePinError,'Round38 original anchor mismatch'):
            self.resolve(self.other)

    def test_v4_redundant_revision_rejected(self):
        self.round38['revisions'][self.round38_only]['sha256']=digest(b'round38-only-original')
        self.write('source-pin-revisions-v4.json',self.round38)
        with self.assertRaisesRegex(pins.SourcePinError,'Redundant Round38 revision'):
            self.resolve()

    def test_v4_all_entries_validated_before_resolving_other_source(self):
        self.round38['revisions'][self.round38_only]['sha256']='invalid'
        self.write('source-pin-revisions-v4.json',self.round38)
        for name in (self.other,self.prior_only,self.v2_only,self.name):
            with self.subTest(source=name):
                with self.assertRaisesRegex(pins.SourcePinError,'Invalid SHA256'):
                    self.resolve(name)

    def test_v4_malformed_hashes_rejected(self):
        for value in ('A'*64,'a'*63,'a'*65,'',None,123,True,[],{}):
            for field in ('originalSha256','previousSha256','sha256','previousReviewedManifestSha256'):
                with self.subTest(value=value,field=field):
                    item=copy.deepcopy(self.round38)
                    target=item if field=='previousReviewedManifestSha256' else item['revisions'][self.round38_only]
                    target[field]=value
                    self.write('source-pin-revisions-v4.json',item)
                    with self.assertRaisesRegex(pins.SourcePinError,'Invalid SHA256'): self.resolve()

    def test_v4_noncanonical_and_unknown_source_paths_rejected(self):
        for name in ('.','Core/\x00.cs','Core/\n.cs','Core/\x7f.cs','../Core/Revised.cs',
                     '/Core/Revised.cs','Core/./Revised.cs','Core//Revised.cs',
                     r'Core\Revised.cs','C:Revised.cs','Core/New.cs'):
            with self.subTest(name=name):
                item=copy.deepcopy(self.round38)
                item['revisions'][name]=item['revisions'].pop(self.round38_only)
                self.write('source-pin-revisions-v4.json',item)
                with self.assertRaisesRegex(pins.SourcePinError,'source path|Round38 source'):
                    self.resolve(self.other)

    def test_v4_missing_and_extra_fields_rejected_at_every_level(self):
        for level in ('manifest','entry','review'):
            original=self.round38 if level=='manifest' else self.round38['revisions'][self.round38_only]
            if level=='review': original=original['review']
            for field in list(original)+['extra']:
                with self.subTest(level=level,field=field):
                    item=copy.deepcopy(self.round38)
                    target=item if level=='manifest' else item['revisions'][self.round38_only]
                    if level=='review': target=target['review']
                    if field=='extra': target[field]='unrecognized'
                    else: del target[field]
                    self.write('source-pin-revisions-v4.json',item)
                    with self.assertRaisesRegex(pins.SourcePinError,'Round38 .*fields|structured Round38 review'):
                        self.resolve()

    def test_v4_malformed_manifest_schema_stage_scope_and_revisions_rejected(self):
        changes={'schema':['mvs-source-pin-revisions/v3',None],
                 'stage':[35,36,37,39,True,38.0,'38'],
                 'note':['',' ',None,[]], 'revisions':[{},[],None]}
        for field,values in changes.items():
            for value in values:
                with self.subTest(field=field,value=value):
                    item=copy.deepcopy(self.round38);item[field]=value
                    self.write('source-pin-revisions-v4.json',item)
                    with self.assertRaises(pins.SourcePinError): self.resolve()

    def test_v4_malformed_entry_and_review_objects_rejected(self):
        for value in (None,[],False,'reviewed'):
            for target in ('entry','review'):
                with self.subTest(value=value,target=target):
                    item=copy.deepcopy(self.round38)
                    if target=='entry': item['revisions'][self.round38_only]=value
                    else: item['revisions'][self.round38_only]['review']=value
                    self.write('source-pin-revisions-v4.json',item)
                    with self.assertRaises(pins.SourcePinError): self.resolve()

    def test_v4_missing_or_malformed_review_data_rejected(self):
        changes={'completeness':['invented-proof',None],
                 'transitionCompleteness':['reviewed-current-with-historical-gap','',None],
                 'stages':[[],[36],[37],[39],[38,38],[True],[38.0],38,None],
                 'reason':['',' ',None,[]], 'limitation':['',' ',None,[]],
                 'evidence':[[],None,'docs/review.md',['docs/review.md','docs/review.md'],
                             ['../review.md'],['/review.md'],['docs/./review.md'],
                             ['docs//review.md'],['docs\\review.md'],['docs/\nreview.md'],[None],[{}]]}
        for field,values in changes.items():
            for value in values:
                with self.subTest(field=field,value=value):
                    item=copy.deepcopy(self.round38)
                    item['revisions'][self.round38_only]['review'][field]=value
                    self.write('source-pin-revisions-v4.json',item)
                    with self.assertRaises(pins.SourcePinError): self.resolve()

    def test_v4_preserves_inherited_v2_and_v3_gap_labels(self):
        for name,previous in ((self.v2_only,digest(b'v2-only-current')),(self.name,digest(b'round36'))):
            self.reviewed['revisions'][name]['review']['completeness']='reviewed-current-with-historical-gap'
            if name in self.successor['revisions']:
                self.successor['revisions'][name]['review']['completeness']='reviewed-current-with-historical-gap'
            self.round38_transition(name,previous)
            self.check_sources()
            item=copy.deepcopy(self.round38)
            item['revisions'][name]['review']['completeness']='complete-retained-chain'
            self.write('source-pin-revisions-v4.json',item)
            with self.subTest(source=name):
                with self.assertRaisesRegex(pins.SourcePinError,'Round38 historical completeness changed'):
                    self.resolve(self.other)
            self.write_all()

    def test_v4_cannot_invent_a_gap_for_direct_applicable_anchors(self):
        for name,previous in ((self.other,digest(b'untouched')),
                              (self.prior_only,digest(b'prior-only-current'))):
            self.round38_transition(name,previous)
            item=copy.deepcopy(self.round38)
            item['revisions'][name]['review']['completeness']='reviewed-current-with-historical-gap'
            self.write('source-pin-revisions-v4.json',item)
            with self.subTest(source=name):
                with self.assertRaisesRegex(pins.SourcePinError,'Round38 historical completeness changed'):
                    self.resolve()
            self.write_all()

    def test_v4_nested_duplicate_keys_rejected(self):
        original=json.dumps(self.round38)
        for key,value in (('sha256',digest(b'round38-only-current')),
                          ('transitionCompleteness','complete-reviewed-transition')):
            field=json.dumps(key)+': '+json.dumps(value)
            raw=original.replace(field,field+', '+field,1)
            with self.subTest(key=key):
                (self.root/'validation/source-pin-revisions-v4.json').write_text(raw)
                with self.assertRaisesRegex(pins.SourcePinError,'Duplicate manifest key'):
                    self.resolve()

    def test_v4_nonfinite_values_rejected_at_every_level(self):
        original=json.dumps(self.round38)
        for literal in ('NaN','Infinity','-Infinity'):
            for field,value in (('stage','38'),('sha256',json.dumps(digest(b'round38-only-current'))),
                                ('reason',json.dumps('Synthetic reviewed transition from an original anchor.'))):
                old=json.dumps(field)+': '+value
                self.assertIn(old,original)
                raw=original.replace(old,json.dumps(field)+': '+literal,1)
                with self.subTest(literal=literal,field=field):
                    (self.root/'validation/source-pin-revisions-v4.json').write_text(raw)
                    with self.assertRaisesRegex(pins.SourcePinError,'Nonfinite manifest value'):
                        self.resolve()

    def test_optimized_python_cannot_disable_v4_contract(self):
        self.round38['revisions'][self.round38_only]['previousSha256']='f'*64;self.write_all()
        code="import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); import source_pins as p; p.ROOT=Path(sys.argv[2]);\ntry: p.expected_source_hash(sys.argv[3],sys.argv[4])\nexcept p.SourcePinError as e: print(e)\nelse: raise SystemExit('invalid v4 manifest accepted')"
        result=subprocess.run([sys.executable,'-O','-c',code,str(Path(pins.__file__).parent),str(self.root),self.name,self.original['sha256'][self.name]],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('Broken Round38 revision chain',result.stdout)


    def round42_transition(self, name, previous, current=b'new-round42-source'):
        item=copy.deepcopy(self.round42['revisions'][self.round42_only])
        item['originalSha256']=self.original['sha256'][name]
        item['previousSha256']=previous
        item['sha256']=digest(current)
        old=self.round38['revisions'].get(name,self.successor['revisions'].get(name,self.reviewed['revisions'].get(name)))
        if old is not None:
            item['review']['completeness']=old['review']['completeness']
        self.round42['revisions'][name]=item
        (self.root/name).write_bytes(current)
        self.write_all()

    def test_v5_transitions_from_original_checkpoint_v2_and_v3(self):
        cases=((self.other,digest(b'untouched')),
               (self.prior_only,digest(b'prior-only-current')),
               (self.v2_only,digest(b'v2-only-current')),
               (self.name,digest(b'round36')),
               (self.round38_only,digest(b'round38-only-current')))
        for name,previous in cases:
            with self.subTest(source=name):
                content=('round42 '+name).encode()
                self.round42_transition(name,previous,content)
                self.assertEqual(self.resolve(name),digest(content))
                self.check_sources()

    def test_v5_previous_hash_must_be_effective_for_each_retained_layer(self):
        cases=((self.other,digest(b'untouched'),[digest(b'original')]),
               (self.prior_only,digest(b'prior-only-current'),[digest(b'prior-only-original')]),
               (self.v2_only,digest(b'v2-only-current'),[digest(b'v2-only-original')]),
               (self.name,digest(b'round36'),[digest(b'original'),digest(b'previous'),digest(b'current')]))
        for name,previous,wrong in cases:
            self.round42_transition(name,previous)
            for value in wrong+['f'*64]:
                with self.subTest(source=name,wrong=value):
                    item=copy.deepcopy(self.round42)
                    item['revisions'][name]['previousSha256']=value
                    self.write('source-pin-revisions-v5.json',item)
                    with self.assertRaisesRegex(pins.SourcePinError,'Broken Round42 revision chain'):
                        self.resolve(self.round42_only)
            self.write_all()

    def test_v5_expected_hash_is_not_derived_from_live_source(self):
        (self.root/self.round42_only).unlink()
        self.assertEqual(self.resolve(self.round42_only),digest(b'round42-only-current'))
        with self.assertRaises(FileNotFoundError): self.check_sources()

    def test_v5_drift_and_rollback_fail_consumer_contract(self):
        for content in (b'unreviewed round42 drift',b'round42-only-original'):
            with self.subTest(content=content):
                (self.root/self.round42_only).write_bytes(content)
                self.assertEqual(self.resolve(self.round42_only),digest(b'round42-only-current'))
                with self.assertRaises(AssertionError): self.check_sources()

    def test_v5_hash_is_bound_to_exact_v4_bytes(self):
        p=self.root/'validation/source-pin-revisions-v4.json'
        p.write_bytes(p.read_bytes()+b' ')
        with self.assertRaisesRegex(pins.SourcePinError,'Reviewed v4 manifest bytes changed'):
            self.resolve(self.other)

    def test_v5_wrong_v4_manifest_hash_rejected(self):
        self.round42['previousReviewedManifestSha256']='f'*64
        self.write('source-pin-revisions-v5.json',self.round42)
        with self.assertRaisesRegex(pins.SourcePinError,'Reviewed v4 manifest bytes changed'):
            self.resolve()

    def test_v5_original_hash_must_preserve_original_anchor(self):
        self.round42['revisions'][self.round42_only]['originalSha256']=digest(b'round42-only-current')
        self.write('source-pin-revisions-v5.json',self.round42)
        with self.assertRaisesRegex(pins.SourcePinError,'Round42 original anchor mismatch'):
            self.resolve(self.other)

    def test_v5_redundant_revision_rejected(self):
        self.round42['revisions'][self.round42_only]['sha256']=digest(b'round42-only-original')
        self.write('source-pin-revisions-v5.json',self.round42)
        with self.assertRaisesRegex(pins.SourcePinError,'Redundant Round42 revision'):
            self.resolve()

    def test_v5_all_entries_validated_before_resolving_other_source(self):
        self.round42['revisions'][self.round42_only]['sha256']='invalid'
        self.write('source-pin-revisions-v5.json',self.round42)
        for name in (self.other,self.prior_only,self.v2_only,self.name):
            with self.subTest(source=name):
                with self.assertRaisesRegex(pins.SourcePinError,'Invalid SHA256'):
                    self.resolve(name)

    def test_v5_malformed_hashes_rejected(self):
        for value in ('A'*64,'a'*63,'a'*65,'',None,123,True,[],{}):
            for field in ('originalSha256','previousSha256','sha256','previousReviewedManifestSha256'):
                with self.subTest(value=value,field=field):
                    item=copy.deepcopy(self.round42)
                    target=item if field=='previousReviewedManifestSha256' else item['revisions'][self.round42_only]
                    target[field]=value
                    self.write('source-pin-revisions-v5.json',item)
                    with self.assertRaisesRegex(pins.SourcePinError,'Invalid SHA256'): self.resolve()

    def test_v5_noncanonical_and_unknown_source_paths_rejected(self):
        for name in ('.','Core/\x00.cs','Core/\n.cs','Core/\x7f.cs','../Core/Revised.cs',
                     '/Core/Revised.cs','Core/./Revised.cs','Core//Revised.cs',
                     r'Core\Revised.cs','C:Revised.cs','Core/New.cs'):
            with self.subTest(name=name):
                item=copy.deepcopy(self.round42)
                item['revisions'][name]=item['revisions'].pop(self.round42_only)
                self.write('source-pin-revisions-v5.json',item)
                with self.assertRaisesRegex(pins.SourcePinError,'source path|Round42 source'):
                    self.resolve(self.other)

    def test_v5_missing_and_extra_fields_rejected_at_every_level(self):
        for level in ('manifest','entry','review'):
            original=self.round42 if level=='manifest' else self.round42['revisions'][self.round42_only]
            if level=='review': original=original['review']
            for field in list(original)+['extra']:
                with self.subTest(level=level,field=field):
                    item=copy.deepcopy(self.round42)
                    target=item if level=='manifest' else item['revisions'][self.round42_only]
                    if level=='review': target=target['review']
                    if field=='extra': target[field]='unrecognized'
                    else: del target[field]
                    self.write('source-pin-revisions-v5.json',item)
                    with self.assertRaisesRegex(pins.SourcePinError,'Round42 .*fields|structured Round42 review'):
                        self.resolve()

    def test_v5_malformed_manifest_schema_stage_scope_and_revisions_rejected(self):
        changes={'schema':['mvs-source-pin-revisions/v4',None],
                 'stage':[35,36,37,39,41,43,True,42.0,'42'],
                 'note':['',' ',None,[]], 'revisions':[{},[],None]}
        for field,values in changes.items():
            for value in values:
                with self.subTest(field=field,value=value):
                    item=copy.deepcopy(self.round42);item[field]=value
                    self.write('source-pin-revisions-v5.json',item)
                    with self.assertRaises(pins.SourcePinError): self.resolve()

    def test_v5_malformed_entry_and_review_objects_rejected(self):
        for value in (None,[],False,'reviewed'):
            for target in ('entry','review'):
                with self.subTest(value=value,target=target):
                    item=copy.deepcopy(self.round42)
                    if target=='entry': item['revisions'][self.round42_only]=value
                    else: item['revisions'][self.round42_only]['review']=value
                    self.write('source-pin-revisions-v5.json',item)
                    with self.assertRaises(pins.SourcePinError): self.resolve()

    def test_v5_missing_or_malformed_review_data_rejected(self):
        changes={'completeness':['invented-proof',None],
                 'transitionCompleteness':['reviewed-current-with-historical-gap','',None],
                 'stages':[[],[36],[37],[39],[42,42],[True],[42.0],42,None],
                 'reason':['',' ',None,[]], 'limitation':['',' ',None,[]],
                 'evidence':[[],None,'docs/review.md',['docs/review.md','docs/review.md'],
                             ['../review.md'],['/review.md'],['docs/./review.md'],
                             ['docs//review.md'],['docs\\review.md'],['docs/\nreview.md'],[None],[{}]]}
        for field,values in changes.items():
            for value in values:
                with self.subTest(field=field,value=value):
                    item=copy.deepcopy(self.round42)
                    item['revisions'][self.round42_only]['review'][field]=value
                    self.write('source-pin-revisions-v5.json',item)
                    with self.assertRaises(pins.SourcePinError): self.resolve()

    def test_v5_preserves_inherited_v2_and_v3_gap_labels(self):
        for name,previous in ((self.v2_only,digest(b'v2-only-current')),(self.name,digest(b'round36'))):
            self.reviewed['revisions'][name]['review']['completeness']='reviewed-current-with-historical-gap'
            if name in self.successor['revisions']:
                self.successor['revisions'][name]['review']['completeness']='reviewed-current-with-historical-gap'
            self.round42_transition(name,previous)
            self.check_sources()
            item=copy.deepcopy(self.round42)
            item['revisions'][name]['review']['completeness']='complete-retained-chain'
            self.write('source-pin-revisions-v5.json',item)
            with self.subTest(source=name):
                with self.assertRaisesRegex(pins.SourcePinError,'Round42 historical completeness changed'):
                    self.resolve(self.other)
            self.write_all()

    def test_v5_cannot_invent_a_gap_for_direct_applicable_anchors(self):
        for name,previous in ((self.other,digest(b'untouched')),
                              (self.prior_only,digest(b'prior-only-current'))):
            self.round42_transition(name,previous)
            item=copy.deepcopy(self.round42)
            item['revisions'][name]['review']['completeness']='reviewed-current-with-historical-gap'
            self.write('source-pin-revisions-v5.json',item)
            with self.subTest(source=name):
                with self.assertRaisesRegex(pins.SourcePinError,'Round42 historical completeness changed'):
                    self.resolve()
            self.write_all()

    def test_v5_nested_duplicate_keys_rejected(self):
        original=json.dumps(self.round42)
        for key,value in (('sha256',digest(b'round42-only-current')),
                          ('transitionCompleteness','complete-reviewed-transition')):
            field=json.dumps(key)+': '+json.dumps(value)
            raw=original.replace(field,field+', '+field,1)
            with self.subTest(key=key):
                (self.root/'validation/source-pin-revisions-v5.json').write_text(raw)
                with self.assertRaisesRegex(pins.SourcePinError,'Duplicate manifest key'):
                    self.resolve()

    def test_v5_nonfinite_values_rejected_at_every_level(self):
        original=json.dumps(self.round42)
        for literal in ('NaN','Infinity','-Infinity'):
            for field,value in (('stage','42'),('sha256',json.dumps(digest(b'round42-only-current'))),
                                ('reason',json.dumps('Synthetic reviewed transition from an original anchor.'))):
                old=json.dumps(field)+': '+value
                self.assertIn(old,original)
                raw=original.replace(old,json.dumps(field)+': '+literal,1)
                with self.subTest(literal=literal,field=field):
                    (self.root/'validation/source-pin-revisions-v5.json').write_text(raw)
                    with self.assertRaisesRegex(pins.SourcePinError,'Nonfinite manifest value'):
                        self.resolve()

    def test_optimized_python_cannot_disable_v5_contract(self):
        self.round42['revisions'][self.round42_only]['previousSha256']='f'*64;self.write_all()
        code="import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); import source_pins as p; p.ROOT=Path(sys.argv[2]);\ntry: p.expected_source_hash(sys.argv[3],sys.argv[4])\nexcept p.SourcePinError as e: print(e)\nelse: raise SystemExit('invalid v5 manifest accepted')"
        result=subprocess.run([sys.executable,'-O','-c',code,str(Path(pins.__file__).parent),str(self.root),self.name,self.original['sha256'][self.name]],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('Broken Round42 revision chain',result.stdout)

    def test_v5_rejects_manifest_rollback_to_each_historical_hash(self):
        self.round38_transition(self.name, digest(b'round36'))
        self.round42_transition(self.name, digest(b'new-round38-source'))
        for content in (b'original', b'previous', b'current', b'round36'):
            item=copy.deepcopy(self.round42)
            item['revisions'][self.name]['sha256']=digest(content)
            self.write('source-pin-revisions-v5.json',item)
            with self.subTest(content=content):
                with self.assertRaisesRegex(pins.SourcePinError,'rolls back to historical source'):
                    self.resolve(self.other)

    def test_v5_preserves_latest_v4_gap_label(self):
        self.reviewed['revisions'][self.name]['review']['completeness']='reviewed-current-with-historical-gap'
        self.successor['revisions'][self.name]['review']['completeness']='reviewed-current-with-historical-gap'
        self.round38_transition(self.name, digest(b'round36'))
        self.round42_transition(self.name, digest(b'new-round38-source'))
        self.check_sources()
        self.round42['revisions'][self.name]['review']['completeness']='complete-retained-chain'
        self.write_all()
        with self.assertRaisesRegex(pins.SourcePinError,'Round42 historical completeness changed'):
            self.resolve(self.other)

    def test_v5_rejects_stale_v4_previous_hash(self):
        self.round42_transition(self.round38_only, digest(b'round38-only-current'))
        self.round42['revisions'][self.round38_only]['previousSha256']=digest(b'round38-only-original')
        self.write_all()
        with self.assertRaisesRegex(pins.SourcePinError,'Broken Round42 revision chain'):
            self.resolve(self.other)


class RepositoryPinTests(unittest.TestCase):
    def test_reviewed_repository_sources_match(self):
        anchors,_=pins._contract()
        for name,anchor in anchors.items():
            with self.subTest(source=name):
                self.assertEqual(digest((pins.ROOT/name).read_bytes()),pins.expected_source_hash(name,anchor))

    def test_historical_manifest_bytes_remain_original(self):
        expected = {
            'ui-patch-baseline.json': 'f616b9060f762d636bc7214f37894845237694cc64f010da91d471697282c22e',
            'checkpoint-source-baseline.json': '77e5002db1ddf0bd3deb3b623f137273067ff37a5d26950de7db60edc5feb53f',
            'source-pin-revisions-v2.json': '2ace7d73f042dff2b3f0bca5d206c7e0f22d70e54fce41588ccb622c94eb0923',
            'source-pin-revisions-v3.json': 'b576b1cf0097da8ecbce5fc1f4e25317d459f8f58c0632ebe7f2b03c3f6262c1',
            'source-pin-revisions-v4.json': 'badcf959206502ccd3f29435ef985ba42ce7ed169c2570066732b8dee17e1011',
            'source-pin-revisions-v5.json': 'fe9420361851ba81a6372d5792e0cae3fa9137a9f92e64cf537b36201848cdd8',
            'source-pin-revisions-v6.json': 'e015878b308c80757e165241b5bbe981fab0933d4c45457d7f5d6502c5070c2b',
            'source-pin-revisions-v7.json': '1cffc492d088817e345bfe2890fa3fb11c30188dd640b430ef04defc42f8c353',
            'source-pin-revisions-v8.json': '649f863b0a2f8f52a7416dcd89af4483eda1d770cd79915411447d05c5e891fe',
        }
        for name, sha in expected.items():
            with self.subTest(manifest=name):
                self.assertEqual(digest((pins.ROOT/'validation'/name).read_bytes()), sha)

    def test_round35_scope_and_historical_gap_labels_are_explicit(self):
        _, reviewed = pins._read('source-pin-revisions-v2.json')
        expected = {
            'Benchmark/BenchmarkDatasets.cs', 'Benchmark/BenchmarkOptions.cs', 'Benchmark/BenchmarkReport.cs',
            'Core/AnalysisEngine.cs', 'Core/EstimationStudy.cs', 'Core/MelsmAnalysis.cs', 'Core/Models.cs',
            'Core/NumericalMethods.cs', 'Core/VarianceAnalysis.cs', 'Infrastructure/CliArguments.cs',
            'Infrastructure/CsvImporter.cs', 'Infrastructure/OutputExporter.cs', 'Infrastructure/PluginManager.cs',
            'Infrastructure/RunAuditor.cs', 'MvsAnalyzer.Cli/HeadlessRun.cs',
            'MvsAnalyzer.Cli/MvsAnalyzer.Cli.csproj', 'MvsAnalyzer.Cli/ScientificCommands.cs',
        }
        gaps = {'Infrastructure/CliArguments.cs', 'MvsAnalyzer.Cli/HeadlessRun.cs',
                'MvsAnalyzer.Cli/MvsAnalyzer.Cli.csproj', 'MvsAnalyzer.Cli/ScientificCommands.cs'}
        self.assertEqual(set(reviewed['revisions']), expected)
        self.assertEqual({name for name, item in reviewed['revisions'].items()
                          if item['review']['completeness'] == 'reviewed-current-with-historical-gap'}, gaps)

    def test_all_review_evidence_paths_exist(self):
        for manifest in ('source-pin-revisions-v2.json','source-pin-revisions-v3.json','source-pin-revisions-v4.json', 'source-pin-revisions-v5.json', 'source-pin-revisions-v6.json', 'source-pin-revisions-v7.json', 'source-pin-revisions-v8.json', 'source-pin-revisions-v9.json', 'source-pin-revisions-v10.json', 'source-pin-revisions-v11.json'):
            _,reviewed=pins._read(manifest)
            for name,record in reviewed['revisions'].items():
                for evidence in record['review']['evidence']:
                    with self.subTest(manifest=manifest,source=name,evidence=evidence):
                        self.assertTrue((pins.ROOT/evidence).is_file())

    def test_round36_scope_and_preserved_historical_gap_are_explicit(self):
        v2_raw,v2=pins._read('source-pin-revisions-v2.json')
        _,v3=pins._read('source-pin-revisions-v3.json')
        name='MvsAnalyzer.Cli/ScientificCommands.cs'
        self.assertEqual(set(v3['revisions']),{name})
        self.assertEqual(v3['previousReviewedManifestSha256'],digest(v2_raw))
        record=v3['revisions'][name]
        self.assertEqual(record['originalSha256'],v2['revisions'][name]['originalSha256'])
        self.assertEqual(record['previousSha256'],v2['revisions'][name]['sha256'])
        self.assertEqual(record['sha256'],'e645752d8b009ea4d5428e856d8741c2ece40d73de0142256587c255462ba8a8')
        self.assertEqual(record['review']['completeness'],'reviewed-current-with-historical-gap')
        self.assertEqual(record['review']['transitionCompleteness'],'complete-reviewed-transition')
        self.assertEqual(record['review']['stages'],[36])

    def test_only_one_effective_round35_pin_changes_in_round36(self):
        anchors,effective=pins._contract()
        _,previous=pins._read('checkpoint-source-baseline.json')
        _,v2=pins._read('source-pin-revisions-v2.json')
        round35=dict(anchors)
        for name,record in previous['sha256'].items(): round35[name]=record['sha256']
        for name,record in v2['revisions'].items(): round35[name]=record['sha256']
        _,v3=pins._read('source-pin-revisions-v3.json')
        round36=dict(round35)
        for name,record in v3['revisions'].items(): round36[name]=record['sha256']
        self.assertEqual({name for name in anchors if round35[name]!=round36[name]},
                         {'MvsAnalyzer.Cli/ScientificCommands.cs'})
        for name in v3['revisions']:
            self.assertEqual(effective[name],round36[name])


    def test_round38_scope_effective_prior_hashes_and_completeness_are_explicit(self):
        _,original=pins._read('ui-patch-baseline.json')
        _,previous=pins._read('checkpoint-source-baseline.json')
        _,v2=pins._read('source-pin-revisions-v2.json')
        v3_raw,v3=pins._read('source-pin-revisions-v3.json')
        _,v4=pins._read('source-pin-revisions-v4.json')
        expected={
            'Benchmark/BenchmarkReport.cs': '049856902263c6404fc91fc2b6c3ba2561ca5f65813a9e8e5bd155d145fced65',
            'Benchmark/BenchmarkCommandLine.cs': '80697a50588711f030b7079d644ea06239b9c8f696036632477422ce1dddcf46',
        }
        self.assertEqual(set(v4['revisions']),set(expected))
        self.assertEqual(v4['previousReviewedManifestSha256'],digest(v3_raw))
        self.assertEqual(v4['stage'],38)
        round36=dict(original['sha256'])
        for name,record in previous['sha256'].items(): round36[name]=record['sha256']
        for layer in (v2,v3):
            for name,record in layer['revisions'].items(): round36[name]=record['sha256']
        self.assertNotIn('Benchmark/BenchmarkCommandLine.cs',v2['revisions'])
        self.assertNotIn('Benchmark/BenchmarkCommandLine.cs',v3['revisions'])
        for name,sha in expected.items():
            with self.subTest(source=name):
                record=v4['revisions'][name]
                self.assertEqual(record['originalSha256'],original['sha256'][name])
                self.assertEqual(record['previousSha256'],round36[name])
                self.assertEqual(record['sha256'],sha)
                self.assertEqual(record['review']['completeness'],'complete-retained-chain')
                self.assertEqual(record['review']['transitionCompleteness'],'complete-reviewed-transition')
                self.assertEqual(record['review']['stages'],[38])
                self.assertEqual(set(record['review']['evidence']),
                                 {'docs/ROUND38_BENCHMARK_OUTPUT_RU.md','validation/round38-results.json'})
        round38=dict(round36)
        for name,record in v4['revisions'].items(): round38[name]=record['sha256']
        self.assertEqual({name for name in round36 if round36[name]!=round38[name]},set(expected))

    def test_round42_scope_effective_prior_hashes_and_completeness_are_explicit(self):
        _,original=pins._read('ui-patch-baseline.json')
        _,previous=pins._read('checkpoint-source-baseline.json')
        effective=dict(original['sha256'])
        historical_reviews={}
        for name,record in previous['sha256'].items(): effective[name]=record['sha256']
        for manifest in ('source-pin-revisions-v2.json','source-pin-revisions-v3.json',
                         'source-pin-revisions-v4.json'):
            raw,layer=pins._read(manifest)
            for name,record in layer['revisions'].items():
                effective[name]=record['sha256']
                historical_reviews[name]=record['review']['completeness']
        _,v5=pins._read('source-pin-revisions-v5.json')
        self.assertEqual(v5['stage'],42)
        self.assertEqual(v5['previousReviewedManifestSha256'],digest(raw))
        changed={'Benchmark/BenchmarkMath.cs','Benchmark/BenchmarkRunner.cs',
                 'Benchmark/BenchmarkReport.cs','Benchmark/BenchmarkFigures.cs',
                 'Benchmark/BenchmarkCommandLine.cs'}
        self.assertEqual(set(v5['revisions']),changed)
        for name,record in v5['revisions'].items():
            with self.subTest(source=name):
                self.assertEqual(record['originalSha256'],original['sha256'][name])
                self.assertEqual(record['previousSha256'],effective[name])
                self.assertEqual(record['review']['completeness'],
                                 historical_reviews.get(name,'complete-retained-chain'))
                self.assertEqual(record['review']['transitionCompleteness'],'complete-reviewed-transition')
                self.assertEqual(record['review']['stages'],[42])
                self.assertEqual(set(record['review']['evidence']),
                                 {'docs/ROUND42_KENDALL_CORRECTION_RU.md','validation/round42-results.json'})
        round42 = dict(effective)
        for name, record in v5['revisions'].items(): round42[name] = record['sha256']
        self.assertEqual({name for name in effective if effective[name] != round42[name]}, changed)

    def test_stage50_scope_effective_prior_hashes_and_completeness_are_explicit(self):
        _,original=pins._read('ui-patch-baseline.json')
        _,previous=pins._read('checkpoint-source-baseline.json')
        effective=dict(original['sha256'])
        historical_reviews={}
        for name,record in previous['sha256'].items(): effective[name]=record['sha256']
        for manifest in ('source-pin-revisions-v2.json','source-pin-revisions-v3.json',
                         'source-pin-revisions-v4.json','source-pin-revisions-v5.json'):
            raw,layer=pins._read(manifest)
            for name,record in layer['revisions'].items():
                effective[name]=record['sha256']
                historical_reviews[name]=record['review']['completeness']
        _,v6=pins._read('source-pin-revisions-v6.json')
        self.assertEqual(v6['stage'],50)
        self.assertEqual(v6['previousReviewedManifestSha256'],digest(raw))
        for name,record in v6['revisions'].items():
            with self.subTest(source=name):
                self.assertEqual(record['originalSha256'],original['sha256'][name])
                self.assertEqual(record['previousSha256'],effective[name])
                self.assertEqual(record['review']['completeness'],
                                 historical_reviews.get(name,'complete-retained-chain'))
                self.assertEqual(record['review']['transitionCompleteness'],'complete-reviewed-transition')
                self.assertEqual(record['review']['stages'],[50])
                self.assertEqual(set(record['review']['evidence']),{'docs/BUG_AUDIT.md'})
        anchors, current = pins._contract()
        stage50 = dict(effective)
        for name, record in v6['revisions'].items(): stage50[name] = record['sha256']
        self.assertEqual({name for name in anchors if effective[name] != stage50[name]}, set(v6['revisions']))
        _, v7 = pins._read('source-pin-revisions-v7.json')
        boundary = dict(stage50)
        for name, record in v7['revisions'].items(): boundary[name] = record['sha256']
        self.assertEqual({name for name in anchors if stage50[name] != boundary[name]},
                         {'Infrastructure/CsvImporter.cs', 'MvsAnalyzer.Cli/HeadlessRun.cs'})
        _, v8 = pins._read('source-pin-revisions-v8.json')
        header = dict(boundary)
        for name, record in v8['revisions'].items(): header[name] = record['sha256']
        self.assertEqual({name for name in anchors if boundary[name] != header[name]}, {'Infrastructure/CsvImporter.cs'})
        _, v9 = pins._read('source-pin-revisions-v9.json')
        export = dict(header)
        for name, record in v9['revisions'].items(): export[name] = record['sha256']
        self.assertEqual({name for name in anchors if header[name] != export[name]},
                         {'Infrastructure/OutputExporter.cs', 'MvsAnalyzer.Cli/HeadlessRun.cs'})
        _, v10 = pins._read('source-pin-revisions-v10.json')
        jobs = dict(export)
        for name, record in v10['revisions'].items(): jobs[name] = record['sha256']
        self.assertEqual({name for name in anchors if export[name] != jobs[name]},
                         {'MvsAnalyzer.Cli/HeadlessRun.cs'})
        self.assertEqual({name for name in anchors if jobs[name] != current[name]},
                         {'Core/AnalysisEngine.cs', 'Core/MelsmAnalysis.cs'})


if __name__=='__main__':
    unittest.main(verbosity=2)
