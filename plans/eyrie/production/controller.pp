# @summary Retain a parked, paired production admission before its first start
plan nest::eyrie::production::controller (
  String                    $series,
  String                    $state_uid,
  String                    $state_guid,
  String                    $receipt,
  Enum['preview', 'retain'] $action = 'preview',
) {
  return run_script('nest/scripts/eyrie-volume-stage', 'kestrel', 'Verify the paired controller and encrypted ledger', {
    '_run_as'   => 'root',
    'arguments' => ['production', $series, $action, $state_uid, $state_guid, $receipt],
  }).first.value['stdout'].chomp
}
