# Upgrade kubeadm workers only. Verify the entire selection before sync.
plan nest::kubernetes::upgrade_node (
  TargetSpec $targets,
  Boolean    $sync            = true,
  Boolean    $upgrade_kubelet = true,
) {
  $nodes = get_targets($targets)
  $probe = 'test -s /etc/kubernetes/kubelet.conf && test ! -e /etc/kubernetes/manifests/kube-apiserver.yaml && test ! -e /etc/systemd/system/eyrie-control.target && printf worker'
  $nodes.each |$target| {
    $role = run_command($probe, $target, 'Verify Kubernetes worker before mutation', {
      _run_as => 'root',
    }).first.value['stdout'].chomp
    if $role != 'worker' {
      fail_plan('Only verified workers can use kubeadm upgrades', 'nest/worker-required')
    }
  }

  if $sync {
    run_command('eix-sync -a', $targets, {
      _run_as => 'root',
    })
  }

  $nodes.each |$target| {
    run_command('emerge --oneshot --verbose kubeadm', $target, {
      _run_as => 'root',
    })
    run_command('kubeadm upgrade node --ignore-preflight-errors=SystemVerification --patches=/etc/kubernetes/patches', $target, {
      _run_as => 'root',
    })
    if $upgrade_kubelet {
      run_command('emerge --oneshot --verbose kubelet', $target, {
        _run_as => 'root',
      })
      run_command('systemctl restart kubelet', $target, {
        _run_as => 'root',
      })
    }
  }
}
