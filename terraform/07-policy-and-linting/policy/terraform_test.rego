# Lesson 07: unit tests for terraform.rego (`conftest verify`), one passing and one failing case per rule.
# Author: Animesh Kumar Dubey
package main

tags := {"owner": "payments", "cost-center": "cc-1042"}

plan(rc) := {"resource_changes": [object.union({"mode": "managed", "change": {"actions": ["create"]}}, rc)]}

change(type, after) := {"address": sprintf("%s.x", [type]), "type": type, "change": {"actions": ["create"], "after": after}}

good_instance := {
	"tags": tags,
	"metadata_options": [{"http_tokens": "required"}],
	"root_block_device": [{"encrypted": true}],
}

test_public_acl_is_denied if {
	deny == {"aws_s3_bucket_acl.x: ACL \"public-read\" makes the bucket public"} with input as plan(change("aws_s3_bucket_acl", {"acl": "public-read"}))
}

test_private_acl_is_allowed if {
	count(deny) == 0 with input as plan(change("aws_s3_bucket_acl", {"acl": "private"}))
}

test_open_ssh_is_denied_also_inside_a_port_range if {
	sg := change("aws_security_group", {"tags": tags, "ingress": [{"cidr_blocks": ["0.0.0.0/0"], "from_port": 0, "to_port": 1024}]})
	deny == {"aws_security_group.x: SSH (22) is open to 0.0.0.0/0"} with input as plan(sg)
}

test_a_rule_for_every_protocol_opens_ssh_too if {
	sg := change("aws_security_group", {"tags": tags, "ingress": [{"cidr_blocks": ["0.0.0.0/0"], "protocol": "-1", "from_port": 0, "to_port": 0}]})
	deny == {"aws_security_group.x: SSH (22) is open to 0.0.0.0/0"} with input as plan(sg)
}

test_ssh_open_to_every_ipv6_address_is_denied if {
	sg := change("aws_security_group", {"tags": tags, "ingress": [{"cidr_blocks": [], "ipv6_cidr_blocks": ["::/0"], "protocol": "tcp", "from_port": 22, "to_port": 22}]})
	deny == {"aws_security_group.x: SSH (22) is open to ::/0"} with input as plan(sg)
}

test_ssh_from_a_private_range_is_allowed if {
	sg := change("aws_security_group", {"tags": tags, "ingress": [{"cidr_blocks": ["10.0.0.0/8"], "from_port": 22, "to_port": 22}]})
	count(deny) == 0 with input as plan(sg)
}

test_missing_tags_are_listed if {
	deny == {"aws_s3_bucket.x: missing required tags cost-center, owner"} with input as plan(change("aws_s3_bucket", {"tags": null}))
}

test_instance_needs_imdsv2_and_encryption if {
	deny == {
		"aws_instance.x: instance metadata must require IMDSv2 tokens",
		"aws_instance.x: root volume must be encrypted",
	} with input as plan(change("aws_instance", {"tags": tags}))
}

test_hardened_instance_is_allowed if {
	count(deny) == 0 with input as plan(change("aws_instance", good_instance))
}

test_deleting_a_bucket_is_denied_but_deleting_a_rule_is_not if {
	bucket := {"address": "aws_s3_bucket.x", "type": "aws_s3_bucket", "change": {"actions": ["delete"], "after": null}}
	deny == {"aws_s3_bucket.x: plan deletes a stateful resource (delete)"} with input as plan(bucket)
	rule := {"address": "aws_security_group.x", "type": "aws_security_group", "change": {"actions": ["delete"], "after": null}}
	count(deny) == 0 with input as plan(rule)
}

test_data_sources_are_ignored if {
	ds := {"address": "data.aws_s3_bucket.x", "mode": "data", "type": "aws_s3_bucket", "change": {"actions": ["read"], "after": {}}}
	count(deny) == 0 with input as {"resource_changes": [ds]}
}
