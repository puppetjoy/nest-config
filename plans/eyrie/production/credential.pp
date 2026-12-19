# @summary Verify or retain the limited attachment bootstrap on encrypted local storage
plan nest::eyrie::production::credential (
  String                             $series,
  String                             $account_uid,
  String                             $receipt,
  Enum['preview', 'retain', 'check'] $action = 'preview',
) {
  return run_script('nest/scripts/eyrie_bootstrap.py', 'kestrel', 'Verify production bootstrap access on Kestrel', {
    '_run_as'   => 'root',
    'arguments' => [$action, $series, $account_uid, $receipt],
  }).first.value['stdout'].chomp
}
