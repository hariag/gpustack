import hashlib
from pathlib import Path
import tempfile
import unittest

from worker_role_abi import FILES,verify_files,verify_no_device
from worker_role_oci import (
    PARENT,PROFILE,ROLE,VENDOR,Pins,Rejected,approved_parent,verify_overlay,
)


class OfflineStageEvidence(unittest.TestCase):
    def setUp(self):
        scratch=tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.directory=Path(scratch.name).resolve()
        self.program=self.directory/"role.py"
        self.program.write_text("pass\n")
        self.pin=Pins("sha256:"+"1"*64,"sha256:"+"2"*64,
                      "sha256:"+hashlib.sha256(self.program.read_bytes()).hexdigest())
        self.layers=["sha256:"+"3"*64,"sha256:"+"4"*64]
        self.parent={"Id":self.pin.parent_config,"Os":"linux","Architecture":"amd64",
                     "RootFS":{"Type":"layers","Layers":self.layers},
                     "Config":{"Labels":{VENDOR:self.pin.vendor_manifest}}}

    def test_approved_parent_local_evidence_does_not_claim_registry_verification(self):
        evidence,_=approved_parent(self.pin,[self.parent],self.program)
        self.assertEqual(evidence["lineage_evidence"],"reviewed_parent_label")
        self.assertIn("no registry verification",evidence["scope"])

    def test_missing_parent_and_manifest_config_role_pin_are_distinct(self):
        with self.assertRaisesRegex(Rejected,"not present"):
            approved_parent(self.pin,[{**self.parent,"Id":self.pin.vendor_manifest}],self.program)
        with self.assertRaisesRegex(Rejected,"distinct"):
            Pins(self.pin.vendor_manifest,self.pin.vendor_manifest,self.pin.role_program).validate()

    def test_reject_wrong_platform_manifest_or_changed_role_program(self):
        with self.assertRaisesRegex(Rejected,"wrong role platform"):
            approved_parent(self.pin,[{**self.parent,"Architecture":"arm64"}],self.program)
        with self.assertRaisesRegex(Rejected,"lacks recorded"):
            approved_parent(self.pin,[{**self.parent,"Config":{"Labels":None}}],self.program)
        self.program.write_text("pass # modified")
        with self.assertRaisesRegex(Rejected,"do not match"):
            approved_parent(self.pin,[self.parent],self.program)

    def test_child_layers_and_role_labels_bound_to_exact_parent(self):
        child_id="sha256:"+"5"*64
        overlay="sha256:"+"6"*64
        child={**self.parent,"Id":child_id,"RootFS":{"Type":"layers","Layers":[*self.layers,overlay]},
            "Config":{"Labels":{PARENT:self.pin.parent_config,VENDOR:self.pin.vendor_manifest,
                              ROLE:self.pin.role_program,PROFILE:"bw150-lab-v1"}}}
        self.assertEqual(verify_overlay(self.pin,self.parent,child,child_id)["overlay_diffid"],overlay)
        with self.assertRaisesRegex(Rejected,"single-layer"):
            verify_overlay(self.pin,self.parent,{**child,"RootFS":{"Type":"layers","Layers":[overlay]}},child_id)

    def test_reject_abi_gpu_rdma_exposure(self):
        verify_no_device(self.directory)
        (self.directory/"kfd").touch()
        with self.assertRaisesRegex(RuntimeError,"must not have GPU"):
            verify_no_device(self.directory)

    def test_only_pinned_roles_and_connector_file_set(self):
        bundle=self.directory/"plugin"
        bundle.mkdir()
        pins={}
        for name in FILES:
            (bundle/name).write_bytes(b"test")
            pins[name]="sha256:"+hashlib.sha256(b"test").hexdigest()
        self.assertEqual(verify_files(bundle,pins,self.program,self.pin.role_program),bundle)
        (bundle/"kv_p_stage.py").write_bytes(b"altered")
        with self.assertRaisesRegex(RuntimeError,"bytes differ"):
            verify_files(bundle,pins,self.program,self.pin.role_program)
        (bundle/"unexpected.py").touch()
        with self.assertRaisesRegex(RuntimeError,"unexpected reviewed"):
            verify_files(bundle,pins,self.program,self.pin.role_program)


if __name__=="__main__":
    unittest.main()
