require 'spec_helper'

RSpec.describe 'Flight Deck snapshot isolation' do
  let(:root) { File.expand_path('../..', __dir__) }
  let(:boards) { '/home/joy/.hermes/kanban/boards' }
  let(:exports) { '/home/joy/.hermes/flight-deck/snapshots' }

  it 'schedules Agent Directory with the managed board publisher' do
    publisher = File.read(File.join(root, 'manifests/service/flight_deck_snapshot.pp'))
    expect(publisher).to match(%r{'flight-deck-directory-snapshot'\s+=> 'agent-directory'})
    expect(publisher).to include(%($root = '#{exports}'))
  end

  { 'flight-deck-dev' => 'agent-requests-dev', 'flight-deck' => 'agent-requests' }.each do |service, board|
    context service do
      let(:config) { YAML.safe_load(File.read(File.join(root, "data/kubernetes/service/#{service}.yaml"))) }
      let(:mounts) { config.fetch('flight_deck_board_mounts') }
      let(:volumes) { config.fetch('flight_deck_board_volumes') }

      it 'mounts replaceable directory and request exports read-only at canonical paths' do
        expect(config.fetch('flight_deck_board_snapshots')).to eq('1')
        [board, 'agent-directory'].each do |slug|
          volume = volumes.find { |v| v.dig('hostPath', 'path') == "#{exports}/#{slug}" }
          expect(mounts).to include({ 'name' => volume.fetch('name'), 'mountPath' => "#{boards}/#{slug}", 'readOnly' => true })
        end
      end

      it 'only exposes log trees from live boards and masks the participant cache snapshot subtree' do
        paths = volumes.map { |v| v.dig('hostPath', 'path') }.compact
        expect(paths.grep(%r{kanban})).to contain_exactly("#{boards}/#{board}/logs", "#{boards}/#{board}/wizard-executions")
        expect(volumes).to include({ 'name' => 'hidden-snapshots', 'emptyDir' => {} })
        expect(mounts).to include({ 'name' => 'hidden-snapshots', 'mountPath' => exports, 'readOnly' => true })
      end
    end
  end
end
