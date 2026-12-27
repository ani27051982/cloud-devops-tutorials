# Lesson 07: OPA policies for `terraform show -json` plans, run with conftest (Rego v1 syntax).
# Author: Animesh Kumar Dubey
#
# They read resource_changes[*].change.after: the values the plan will create or update. Values
# that are "known after apply" are absent from `after`, so a rule that needs a value treats
# "not known" as "not compliant" (an unknown metadata option is not IMDSv2). The ACL and SSH
# rules look for a bad value instead: they cannot deny one that is not known yet.
package main

taggable := {"aws_s3_bucket", "aws_security_group", "aws_instance"}

required_tags := {"owner", "cost-center"}

stateful := {"aws_s3_bucket", "aws_db_instance", "aws_ebs_volume", "aws_dynamodb_table"}

# Managed resources the plan creates or updates (deletes have no `after`).
writes contains rc if {
	some rc in input.resource_changes
	rc.mode == "managed"
	some action in rc.change.actions
	action in {"create", "update"}
}

deny contains msg if {
	some rc in writes
	rc.type == "aws_s3_bucket_acl"
	rc.change.after.acl in {"public-read", "public-read-write"}
	msg := sprintf("%s: ACL %q makes the bucket public", [rc.address, rc.change.after.acl])
}

deny contains msg if {
	some rc in writes
	rc.type == "aws_security_group"
	some rule in rc.change.after.ingress
	allows_ssh(rule)
	some key in {"cidr_blocks", "ipv6_cidr_blocks"}
	some cidr in rule[key]
	cidr in {"0.0.0.0/0", "::/0"}
	msg := sprintf("%s: SSH (22) is open to %s", [rc.address, cidr])
}

allows_ssh(rule) if {
	rule.from_port <= 22
	rule.to_port >= 22
}

# Protocol -1 is every protocol and port; its from_port and to_port are 0.
allows_ssh(rule) if rule.protocol == "-1"

deny contains msg if {
	some rc in writes
	rc.type in taggable
	missing := required_tags - tag_keys(rc.change.after)
	count(missing) > 0
	msg := sprintf("%s: missing required tags %s", [rc.address, concat(", ", sort(missing))])
}

deny contains msg if {
	some rc in writes
	rc.type == "aws_instance"
	not imdsv2_required(rc.change.after)
	msg := sprintf("%s: instance metadata must require IMDSv2 tokens", [rc.address])
}

deny contains msg if {
	some rc in writes
	rc.type == "aws_instance"
	not root_volume_encrypted(rc.change.after)
	msg := sprintf("%s: root volume must be encrypted", [rc.address])
}

# A plan that deletes (or replaces) stateful data needs a human, not a pipeline.
deny contains msg if {
	some rc in input.resource_changes
	rc.type in stateful
	"delete" in rc.change.actions
	msg := sprintf("%s: plan deletes a stateful resource (%s)", [rc.address, concat("+", rc.change.actions)])
}

tag_keys(after) := {k | some k, _ in after.tags} if is_object(after.tags)

tag_keys(after) := set() if not is_object(after.tags)

imdsv2_required(after) if {
	some m in after.metadata_options
	m.http_tokens == "required"
}

root_volume_encrypted(after) if {
	some d in after.root_block_device
	d.encrypted == true
}
