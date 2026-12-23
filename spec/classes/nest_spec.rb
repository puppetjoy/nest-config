require 'spec_helper'

describe 'nest' do
  stage0 = [
    'nest::base::distcc',
    'nest::base::locale',
    'nest::base::portage',
  ]

  stage1 = [
    'nest::base::bird',
    'nest::base::branding',
    'nest::base::certs',
    'nest::base::cli',
    'nest::base::containers',
    'nest::base::distcc',
    'nest::base::distccd',
    'nest::base::eyaml',
    'nest::base::fail2ban',
    'nest::base::firewall',
    'nest::base::fs',
    'nest::base::gentoo',
    'nest::base::git',
    'nest::base::gpu',
    'nest::base::hosts',
    'nest::base::locale',
    'nest::base::mta',
    'nest::base::network',
    'nest::base::packages',
    'nest::base::policykit',
    'nest::base::portage',
    'nest::base::puppet',
    'nest::base::qemu',
    'nest::base::ruby',
    'nest::base::scripts',
    'nest::base::ssh',
    'nest::base::sudo',
    'nest::base::systemd',
    'nest::base::timesyncd',
    'nest::base::users',
    'nest::base::vmware',
    'nest::base::wifi',
  ]

  stage2 = [
    'nest::base::console',
    'nest::base::dracut',
    'nest::base::firmware',
    'nest::base::fstab',
    'nest::base::kernel',
    'nest::base::openvpn',
    'nest::base::plymouth',
    'nest::base::zfs',
  ]

  stage3 = [
    'nest::base::bootloader',
    'nest::base::kexec',
  ]

  darwin = [
    'nest::app::codex',
    'nest::app::vscode',
    'nest::base::autofs',
    'nest::base::certs',
    'nest::base::eyaml',
    'nest::base::homebrew',
    'nest::base::openvpn',
    'nest::base::packages',
    'nest::base::puppet',
    'nest::base::ruby',
    'nest::base::ssh',
    'nest::base::sudo',
    'nest::base::users',
    'nest::gui::firefox',
    'nest::gui::fonts',
    'nest::gui::packages',
    'nest::gui::terminals',
    'nest::tool::bolt',
    'nest::tool::pdk',
  ]

  workstation = [
    'nest::app::bitwarden',
    'nest::app::vscode',
    'nest::gui::cups',
    'nest::gui::cursor',
    'nest::gui::dunst',
    'nest::gui::firefox',
    'nest::gui::fonts',
    'nest::gui::greetd',
    'nest::gui::media',
    'nest::gui::packages',
    'nest::gui::plasma',
    'nest::gui::sway',
    'nest::gui::terminals',
    'nest::gui::xmonad',
    'nest::gui::xorg',
    'nest::gui::xresources',
    'nest::service::bluetooth',
    'nest::service::pipewire',
    'nest::tool::bolt',
    'nest::tool::minicom',
    'nest::tool::pdk',
    'nest::tool::qemu',
  ]

  mobile = [
    'nest::gui::cups',
    'nest::gui::environment',
    'nest::gui::firefox',
    'nest::gui::fonts',
    'nest::gui::gnome',
    'nest::gui::media',
    'nest::gui::packages',
    'nest::gui::terminals',
    'nest::gui::xresources',
    'nest::service::bluetooth',
    'nest::service::pipewire',
  ]

  mobile_should_not = workstation + ['nest::base::wifi']

  on_supported_os.each do |os, facts|
    case os
    when %r{^gentoo-}
      context 'on Gentoo' do
        let(:facts) do
          facts
        end

        it_should_and_should_not_contain_classes(stage1 + stage2, workstation + mobile + stage3)

        # A pending reboot or rollback can select a release other than uname -r.
        [
          ['amd64', 'generic', '6.18.57'],
          ['amd64', 'generic', '6.18.56-storage1'],
          ['arm64', 'raspberrypi5', '6.18.56-storage1'],
          ['riscv', 'milkv-pioneer', '6.18.57-storage1'],
          ['amd64', 'generic', '6.18.71'],
        ].each do |arch, platform, running|
          context "when converging #{platform} on #{running}" do
            let(:facts) do
              facts.merge(kernelrelease: running, machine_id: 'test', profile: { architecture: arch, platform: platform, variant: 'server' })
            end
            let(:params) { { kexec: true } }

            it 'leaves the selected boot and rollback payloads untouched', :aggregate_failures do
              is_expected.to compile.with_all_deps
              is_expected.not_to contain_exec('kernel-install')
              is_expected.not_to contain_nest__lib__build('kernel')
              is_expected.not_to contain_file('/boot/loader/loader.conf')
              is_expected.not_to contain_file('/etc/default/kexec-load')
              is_expected.not_to contain_service('kexec-load')
              is_expected.not_to contain_file('/boot/overlays')
              is_expected.not_to contain_file('/boot/config.txt')
              is_expected.not_to contain_file('/boot/riscv64/test-bundle.conf')
              is_expected.not_to contain_file('/boot/riscv64/boot-bundle.conf')
            end

            context 'when building the next generation' do
              let(:facts) { super().merge(build: 'stage3') }

              it 'selects the unsuffixed build rather than the running ABI', :aggregate_failures do
                is_expected.to compile.with_all_deps
                is_expected.to contain_exec('kernel-install').with_command(%r{kernel-install add [0-9.]+ /})
                is_expected.to contain_file('/boot/loader/loader.conf').with_content(%r{^default test-[0-9.]+\.conf$})
                is_expected.to contain_file('/etc/default/kexec-load').with_content(%r{^IMAGE=/boot/test/[0-9.]+/linux$})
              end
            end
          end
        end

        context 'when explicitly installing a prepared kernel with early firmware' do
          let(:facts) { facts.merge(force_kernel_install: '1') }
          let(:params) { { initramfs_firmware: ['/lib/firmware/i915/dg2_huc_gsc.bin'] } }

          it { is_expected.to compile.with_all_deps }
          it { is_expected.to contain_exec('kernel-install').that_subscribes_to('Class[nest::base::dracut]') }

          # Regression: built-in i915 firmware is not discovered by the module scan.
          it do
            is_expected.to contain_file('/etc/dracut.conf.d/20-firmware.conf')
              .with_content("install_items+=\" /lib/firmware/i915/dg2_huc_gsc.bin \"\n")
              .that_requires('Package[sys-kernel/linux-firmware]')
          end
        end

        # Regression: ignoring activation failure allowed zfs mount -a to stack
        # an inactive root after failed canmount or promotion operations.
        it do
          is_expected.to contain_file('/etc/systemd/system/zfs-mount.service.d/10-activate-be.conf')
            .with_content("[Service]\nExecStartPre=/usr/bin/nest beadm activate\n")
            .with_tag('nest_cli_safety')
            .that_requires('Package[app-admin/nest-cli]')
            .that_notifies('Nest::Lib::Systemd_reload[zfs]')
        end

        it { is_expected.to contain_nest__lib__systemd_reload('zfs').with_tag('nest_cli_safety') }

        it { is_expected.not_to contain_service('nest-update-state') }

        context 'with shared update state enabled' do
          let(:params) { { update_state: true } }

          it do
            is_expected.to contain_service('nest-update-state')
              .with(ensure: 'running', enable: true)
              .that_requires('File[/usr/local/sbin/nest-update-state]')
              .that_requires('Nest::Lib::Systemd_reload[nest-update-state]')
              .that_requires('Package[app-admin/nest-cli]')
          end

          context 'building an offline host root' do
            let(:facts) { facts.merge(build: 'stage3', is_container: true, systemd: false) }

            it { is_expected.to contain_service('nest-update-state').with(ensure: nil, enable: true) }
          end
        end

        context 'with a required wired uplink' do
          let(:facts) { facts.merge(profile: { variant: 'server' }, is_container: false) }
          let(:params) { { wired_uplinks: ['br0'], wifi: false } }

          it 'renders an executable wait command rather than a Puppet placeholder' do
            path = '/etc/systemd/system/systemd-networkd-wait-online.service.d/20-wired-online.conf'
            is_expected.to contain_file(path).with_content(%r{^ExecStart=/bin/sh -ec '/usr/lib/systemd/systemd-networkd-wait-online --interface=br0:routable --ipv4 --timeout=600 && exec })
          end
        end

        context 'with networkd-managed host links' do
          let(:facts) { facts.merge(profile: { variant: 'server' }) }

          # Regression: configuring a Podman bridge deleted the live BIRD VIP route.
          it do
            is_expected.to contain_file_line('systemd-networkd-disable-ManageForeignRoutes').with(
              path: '/etc/systemd/networkd.conf',
              line: 'ManageForeignRoutes=no',
              match: '^#?ManageForeignRoutes=',
            ).that_notifies('Service[systemd-networkd]')
          end
        end

        context 'and variant => workstation' do # rubocop:disable RSpec/EmptyExampleGroup
          let(:facts) do
            facts.merge({ profile: { variant: 'workstation' } })
          end

          it_should_and_should_not_contain_classes(workstation, mobile)
        end

        context 'and variant => mobile' do # rubocop:disable RSpec/EmptyExampleGroup
          let(:facts) do
            facts.merge({ profile: { variant: 'mobile' } })
          end

          it_should_and_should_not_contain_classes(mobile, mobile_should_not)
        end

        context 'building stage0' do # rubocop:disable RSpec/EmptyExampleGroup
          let(:facts) do
            facts.merge({ build: 'stage0' })
          end

          it_should_and_should_not_contain_classes(stage0, stage1 + stage2 + stage3 + workstation + mobile - stage0)
        end

        context 'building stage1' do
          let(:facts) do
            facts.merge({ build: 'stage1' })
          end

          it_should_and_should_not_contain_classes(stage1, stage2 + stage3 + workstation + mobile)

          { 'arm' => 'lib', 'amd64' => 'lib64', 'arm64' => 'lib64', 'riscv' => 'lib64' }.each do |architecture, libdir|
            context "with the #{architecture} native library directory" do
              let(:facts) { facts.merge(libdir: libdir, profile: { architecture: architecture, variant: 'server' }) }

              it do
                is_expected.to contain_file("/usr/#{libdir}/libnssckbi.so").with(
                  ensure: 'link',
                  target: "/usr/#{libdir}/pkcs11/p11-kit-trust.so",
                  require: 'Nest::Lib::Package[app-crypt/p11-kit]',
                )
              end

              it { is_expected.not_to contain_file("/usr/#{(libdir == 'lib') ? 'lib64' : 'lib'}/libnssckbi.so") }
            end
          end

          context 'in an offline container' do
            let(:facts) { facts.merge(build: 'stage1', is_container: true, systemd: false) }

            it { is_expected.to contain_service('sshd').with(provider: 'systemd_offline', ensure: nil, enable: true) }
          end

          context 'on a live systemd host' do
            let(:facts) { facts.merge(build: 'stage1', is_container: false, systemd: true) }

            it { is_expected.to contain_service('sshd').with(provider: 'systemd', enable: true) }
          end

          context 'in a live systemd container' do
            let(:facts) { facts.merge(build: 'stage1', is_container: true, systemd: true) }

            it { is_expected.to contain_service('sshd').with(provider: 'systemd', ensure: nil, enable: true) }
          end

          context 'and variant => workstation' do # rubocop:disable RSpec/EmptyExampleGroup
            let(:facts) do
              facts.merge({ build: 'stage1', profile: { variant: 'workstation' } })
            end

            it_should_and_should_not_contain_classes(workstation, mobile)
          end

          context 'and variant => mobile' do # rubocop:disable RSpec/EmptyExampleGroup
            let(:facts) do
              facts.merge({ build: 'stage1', profile: { variant: 'mobile' } })
            end

            it_should_and_should_not_contain_classes(mobile, mobile_should_not)
          end
        end

        context 'building stage2' do
          let(:facts) do
            facts.merge({ build: 'stage2' })
          end

          it_should_and_should_not_contain_classes(stage1 + stage2, stage3 + workstation + mobile)

          context 'and variant => workstation' do # rubocop:disable RSpec/EmptyExampleGroup
            let(:facts) do
              facts.merge({ build: 'stage2', profile: { variant: 'workstation' } })
            end

            it_should_and_should_not_contain_classes(workstation, mobile)
          end

          context 'and variant => mobile' do # rubocop:disable RSpec/EmptyExampleGroup
            let(:facts) do
              facts.merge({ build: 'stage2', profile: { variant: 'mobile' } })
            end

            it_should_and_should_not_contain_classes(mobile, mobile_should_not)
          end
        end

        shared_examples 'stage3' do
          it_should_and_should_not_contain_classes(stage1 + stage2 + stage3, workstation + mobile)
        end

        context 'building stage3' do
          let(:facts) do
            facts.merge({ build: 'stage3' })
          end

          it_behaves_like 'stage3'

          context 'and variant => workstation' do # rubocop:disable RSpec/EmptyExampleGroup
            let(:facts) do
              facts.merge({ build: 'stage3', profile: { variant: 'workstation' } })
            end

            it_should_and_should_not_contain_classes(workstation, mobile)
          end

          context 'and variant => mobile' do # rubocop:disable RSpec/EmptyExampleGroup
            let(:facts) do
              facts.merge({ build: 'stage3', profile: { variant: 'mobile' } })
            end

            it_should_and_should_not_contain_classes(mobile, mobile_should_not)
          end
        end

        context 'building kernel' do
          let(:facts) do
            facts.merge({ build: 'kernel' })
          end

          it_behaves_like 'stage3'
        end

        context 'building Gufo on Zen 5 Stage1' do
          let(:facts) { facts.merge(build: 'gufo', is_container: true, available_cpus: 7, profile: { cpu: 'zen5', variant: 'server' }) }

          it { is_expected.to compile.with_all_deps }
          it { is_expected.to contain_package('dev-lang/rust') }
          it { is_expected.not_to contain_package('dev-lang/rust-bin') }
          it { is_expected.not_to contain_package_accept_keywords('llvm-core/llvm') }

          it 'keeps profile defaults and shares the CPU budget without nested parallel builds', :aggregate_failures do
            is_expected.to contain_file_line('gufo-EMERGE_DEFAULT_OPTS').with_line('EMERGE_DEFAULT_OPTS="${EMERGE_DEFAULT_OPTS} --jobs=1 --load-average=8"')
            is_expected.to contain_file_line('gufo-MAKEOPTS').with_line('MAKEOPTS="-j7"')
            is_expected.to contain_file_line('gufo-NINJAOPTS').with_line('NINJAOPTS="-j7"')
            is_expected.to contain_file('/usr/src/gufo/build.sh').with_content(%r{CARGO_BUILD_JOBS=7 cmake --build build --parallel 1 --target gufo_rust_cargo})
            is_expected.to contain_file('/usr/src/gufo/build.sh').with_content(%r{CARGO_BUILD_JOBS=1 cmake --build build --parallel 7 --target gufo})
          end

          it 'installs the Rust audio and ROCm development dependencies before configuring Gufo', :aggregate_failures do
            ['media-libs/opus', 'sci-libs/hipBLAS-common', 'sci-libs/rocPRIM'].each do |atom|
              is_expected.to contain_package(atom)
              is_expected.to contain_nest__lib__package(atom).that_comes_before('Nest::Lib::Build[gufo]')
            end
          end

          it 'loads the XRT backend before Cargo and preserves it through cleanup', :aggregate_failures do
            is_expected.to contain_exec('gufo-xrt').that_requires('Nest::Lib::Package[sys-apps/util-linux]').that_comes_before('Nest::Lib::Build[gufo]')
            is_expected.to contain_file('/usr/src/gufo/build.sh').with_content(%r{--target gufo_npu_xrt .*ctypes.CDLL.*libgufo_npu_xrt\.so.*--target gufo_rust_cargo})
            is_expected.to contain_file('/usr/local/lib/gufo/libgufo_npu_xrt.so').that_comes_before('File[/usr/src/gufo/build]')
            is_expected.to contain_package('sci-libs/rocWMMA')
          end

          it 'enables HIP and its transitive dependencies before emerging HIP', :aggregate_failures do
            ['dev-util/hip', 'dev-util/hipcc', 'sci-libs/hipBLAS', 'sci-libs/hipBLASLt', 'sci-libs/hipCUB', 'sci-libs/rocBLAS', 'dev-util/Tensile', 'sci-libs/rocPRIM'].each do |atom|
              is_expected.to contain_package_accept_keywords(atom).with_accept_keywords('~amd64').that_comes_before('Nest::Lib::Package[dev-util/hip]')
            end
          end
        end

        context 'building bolt' do # rubocop:disable RSpec/EmptyExampleGroup
          let(:facts) do
            facts.merge({ build: 'bolt' })
          end

          it_should_and_should_not_contain_classes(stage1 + ['nest::tool::bolt'], stage2 + stage3 + workstation + mobile)
        end

        context 'building pdk' do # rubocop:disable RSpec/EmptyExampleGroup
          let(:facts) do
            facts.merge({ build: 'pdk' })
          end

          it_should_and_should_not_contain_classes(stage1 + ['nest::tool::pdk'], stage2 + stage3 + workstation + mobile)
        end

        context 'building r10k' do # rubocop:disable RSpec/EmptyExampleGroup
          let(:facts) do
            facts.merge({ build: 'r10k' })
          end

          it_should_and_should_not_contain_classes(stage1 + ['nest::tool::r10k'], stage2 + stage3 + workstation + mobile)
        end
      end

    when %r{^darwin-}
      context 'on macOS' do # rubocop:disable RSpec/EmptyExampleGroup
        let(:facts) do
          os_facts = facts[:os] || facts['os']
          release_facts = os_facts[:release] || os_facts['release']

          facts.merge(
            homebrew_clt_installed: true,
            homebrew_owner: 'joy',
            identity: { 'user' => 'root' },
            os: os_facts.merge(
              architecture: 'arm64',
              release: release_facts.merge(major: '25'),
            ),
          )
        end

        it_should_and_should_not_contain_classes(darwin, stage1 + stage2 + stage3 + workstation + mobile)
      end
    end
  end
end
