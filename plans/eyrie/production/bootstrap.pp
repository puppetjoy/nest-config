# @summary Grant or revoke cold-start access for one production attachment account
plan nest::eyrie::production::bootstrap (
  String                                      $series,
  String                                      $account_uid,
  Enum['preview', 'grant', 'check', 'revoke'] $action  = 'preview',
  String                                      $receipt = 'none',
) {
  return run_script('nest/scripts/eyrie-bootstrap', 'localhost', 'Manage production cold-start access', {
    'arguments' => [$series, $account_uid, $action, $receipt],
  }).first.value['stdout'].chomp
}
