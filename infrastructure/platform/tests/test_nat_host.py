"""Tests for the NAT instance files (infrastructure/platform/nat-host/) and nat.tf.

Run from the repository root:

    python -m unittest discover -s infrastructure/platform/tests -v
"""

import re
import shutil
import subprocess
import unittest
from pathlib import Path

PLATFORM = Path(__file__).resolve().parents[1]
HOST = PLATFORM / "nat-host"


class NatHostTests(unittest.TestCase):
    def test_files_use_unix_line_endings(self):
        for path in (p for p in HOST.iterdir() if p.is_file()):
            self.assertNotIn(b"\r", path.read_bytes(), path.name)

    @unittest.skipUnless(
        shutil.which("bash") and subprocess.run(["bash", "-c", "true"], capture_output=True).returncode == 0,
        "no working bash",
    )
    def test_setup_script_parses(self):
        subprocess.run(["bash", "-n", "nat-setup.sh"], cwd=HOST, check=True)

    def test_only_https_from_the_application_subnets_is_forwarded(self):
        script = (HOST / "nat-setup.sh").read_text()
        self.assertIn("iptables -P FORWARD DROP", script)
        # Both the address translation and the forwarding rule are limited to one source range
        # and one destination port; nothing is forwarded for any other protocol or port.
        for line in re.findall(r'^\s*iptables .*MASQUERADE.*$|^\s*iptables -A FORWARD -i .*$', script, re.MULTILINE):
            self.assertIn('-s "$cidr"', line)
            self.assertIn("-p tcp --dport 443", line)
        self.assertEqual(script.count("MASQUERADE"), 1)  # a single translation rule per source range
        self.assertIn("ESTABLISHED,RELATED", script)
        self.assertNotIn("ACCEPT -j", script)
        self.assertNotRegex(script, r"iptables -P (INPUT|FORWARD) ACCEPT")

    def test_forwarding_survives_a_reboot(self):
        unit = (HOST / "livefolio-nat.service").read_text()
        cloud_init = (HOST / "cloud-init.yaml.tftpl").read_text()
        self.assertIn("WantedBy=multi-user.target", unit)
        self.assertIn("systemctl enable --now livefolio-nat.service", cloud_init)
        self.assertIn("/usr/local/bin/livefolio-nat-setup.sh", unit)
        self.assertIn("path: /usr/local/bin/livefolio-nat-setup.sh", cloud_init)

    def test_every_template_variable_is_supplied_by_terraform(self):
        template = set(re.findall(r"\$\{(\w+)\}", (HOST / "cloud-init.yaml.tftpl").read_text()))
        terraform = (PLATFORM / "nat.tf").read_text()
        block = terraform[terraform.index("templatefile("):]
        block = block[: block.index("})")]
        self.assertEqual(template, set(re.findall(r"^\s+(\w+)\s+=", block, re.MULTILINE)))

    def test_instance_settings_that_make_it_a_nat(self):
        source = (PLATFORM / "nat.tf").read_text()
        self.assertIn("source_dest_check = false", source)
        self.assertIn("network_interface_id   = aws_instance.nat.primary_network_interface_id", source)
        self.assertIn('http_tokens                 = "required"', source)
        self.assertNotIn("aws_nat_gateway", source)

    def test_database_subnets_are_not_given_a_route_to_the_internet(self):
        source = (PLATFORM / "nat.tf").read_text()
        code = "\n".join(line for line in source.splitlines() if not line.lstrip().startswith("#"))
        self.assertNotIn("aws_subnet.private", code)
        self.assertNotIn("aws_route_table.private", code)
        network = (PLATFORM / "network.tf").read_text()
        isolated = network[network.index('resource "aws_route_table" "private"'):]
        isolated = isolated[: isolated.index("\n}\n")]
        self.assertNotIn("aws_route", isolated.replace('resource "aws_route_table"', ""))
        self.assertNotIn("0.0.0.0/0", network[network.index('resource "aws_route_table_association" "private"'):
                                              network.index("# --- Security groups ---")])
        # The database group has no outbound rule at all.
        self.assertNotIn("aws_vpc_security_group_egress_rule\" \"database", network)

    def test_every_outbound_dependency_of_the_backend_is_https(self):
        """The NAT forwards TCP 443 only, so nothing the backend calls may use another port.

        Cognito (JWKS), the preview API (API Gateway), ECR, S3, SSM and Session Manager,
        Secrets Manager, CloudWatch Logs and metrics, and CloudFront invalidation are all HTTPS
        AWS endpoints. The database is inside the VPC and is not routed through the NAT.
        """
        api = PLATFORM.parents[1] / "apps" / "api"
        for path in api.glob("*.py"):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                code = line.split("#")[0]
                if "http://" in code and "127.0.0.1" not in code and "localhost" not in code:
                    self.fail(f"{path.name}:{number} uses plain HTTP: {code.strip()}")
        backend_env = (PLATFORM / "backend_host.tf").read_text(encoding="utf-8")
        self.assertIn('PREVIEW_API_BASE_URL = "https://', backend_env)
        self.assertIn('COGNITO_ISSUER                = "https://', backend_env)
        nat = (PLATFORM / "nat.tf").read_text(encoding="utf-8")
        self.assertEqual(nat.count("from_port         = 443"), 1)  # the only egress rule of the NAT group's outbound side


if __name__ == "__main__":
    unittest.main()
