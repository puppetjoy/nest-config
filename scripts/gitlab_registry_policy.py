#!/usr/bin/python3 -I
"""Restore only the missing GitLab Registry policy under exclusive maintenance."""
import json
import subprocess
import sys
import xml.etree.ElementTree as ET

BINDINGS = {
    'test': (18443, 'ba-9c622217-6f74-41d8-aa92-2d7f3263202d', 'bucket-4aeb14df-cd19-41df-801a-35be647cb3bc'),
    'production': (19443, 'ba-2f932802-bb7e-4d73-8cd0-2246eb3592d5', 'bucket-c21e4051-9655-4e76-acba-09b3fea56600'),
}


def main(scope, account, bucket, action):
    port, principal, physical = BINDINGS[scope]
    if (account, bucket) != (principal, physical):
        sys.exit('Unexpected GitLab Registry binding')
    desired = {'Version': '2012-10-17', 'Statement': [{
        'Sid': 'GitLabRegistryPrivateObjects', 'Effect': 'Allow',
        'Principal': {'AWS': f'arn:aws:iam::000000000000:user/{account}'},
        'Action': ['s3:PutObjectAcl', 's3:CreateMultipartUpload'],
        'Resource': f'arn:aws:s3:::{bucket}/docker/registry/v2/*',
        'Condition': {'StringEquals': {'s3:x-amz-acl': 'private'}},
    }]}
    directory = f'/srv/eyrie/s3-{scope}/private'
    with open(directory + '/iam.json', encoding='utf-8') as stream:
        admin, = json.load(stream)['identities']
    key = admin['credentials'][0]
    auth = json.dumps(key['accessKey'] + ':' + key['secretKey'])

    def request(*options):
        result = subprocess.run([
            '/usr/bin/curl', '-q', '-sS', '--max-time', '20', '--noproxy', '*',
            '--cacert', directory + '/server.crt', '--aws-sigv4', 'aws:amz:us-east-1:s3',
            '--config', '-', '--write-out', '%{http_code}', *options,
            f'https://172.22.4.3:{port}/{bucket}?policy',
        ], input=f'user = {auth}\n', text=True, capture_output=True, check=True)
        return int(result.stdout[-3:]), result.stdout[:-3]

    status, body = request()
    if status == 404 and ET.fromstring(body).findtext('Code') == 'NoSuchBucketPolicy':
        if action != 'restore':
            print(scope, bucket, 'missing policy')
            return
        status, _ = request('-X', 'PUT', '-H', 'Content-Type: application/json', '--data-binary', json.dumps(desired))
        if status not in (200, 204):
            sys.exit(f'Policy PUT returned {status}; inspect before retry')
        status, body = request()
    if status != 200 or json.loads(body) != desired:
        sys.exit('Unexpected policy or read failure; stop and reconcile')
    print(scope, bucket, 'verified private GitLab Registry policy')


if __name__ == '__main__':
    main(*sys.argv[1:])
