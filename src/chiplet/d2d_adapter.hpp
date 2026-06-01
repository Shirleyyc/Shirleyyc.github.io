#pragma once

#include <deque>
#include <iostream>
#include <string>
#include <vector>

#include "credit.hpp"
#include "d2d_rx_engine.hpp"
#include "d2d_tx_engine.hpp"
#include "flitchannel.hpp"
#include "timed_module.hpp"
#include "ucie.hpp"
#include "ucie_phy.hpp"

typedef Channel<Credit> CreditChannel;

class Configuration;

class D2DAdapter : public TimedModule {
public:
  D2DAdapter(const Configuration & config, Module * parent, const std::string & name,
             int local_router_id, int remote_router_id);
  ~D2DAdapter() override;

  void ConnectLocalTx(FlitChannel * flit_in, CreditChannel * credit_out);
  void ConnectLocalRx(FlitChannel * flit_out, CreditChannel * credit_in);
  void ConnectRemoteTx(UciePhyBeatChannel * data_out, UcieFlowControlChannel * flow_in);
  void ConnectRemoteRx(UciePhyBeatChannel * data_in, UcieFlowControlChannel * flow_out);

  void SetInitialRemoteWindow(int slots);

  void ReadInputs() override;
  void Evaluate() override;
  void WriteOutputs() override;
  void Display(std::ostream & os = std::cout) const override;

private:
  int _num_classes;
  int _ready_feedback_delay;
  bool _packetization_enabled;
  bool _scheduler_contention_enabled;
  bool _rx_release_enabled;
  bool _ready_gating_enabled;

  struct FlowControlState {
    bool remote_window_valid;
    int remote_free_slots;
    std::vector<int> remote_class_ready;
    std::vector<int> remote_free_slots_by_class;
    bool last_advertised_window_valid;
    int last_advertised_free_slots;
    std::vector<int> last_advertised_class_ready;
    std::vector<int> last_advertised_free_slots_by_class;
    std::deque<UcieFlowControl *> pending_remote_flow_updates;

    FlowControlState()
      : remote_window_valid(true),
        remote_free_slots(0),
        last_advertised_window_valid(true),
        last_advertised_free_slots(0)
    {
    }
  };

  struct AdapterStats {
    long long sample_cycles;
    long long class_buffer_occupancy_sum;
    long long packed_ucie_occupancy_sum;
    long long rx_buffer_occupancy_sum;
    long long pack_size_sum;
    long long ucie_flits_sent;
    long long boundary_queue_latency_sum;
    long long boundary_queue_latency_samples;
    long long link_active_cycles;
    long long phy_ready_occupancy_sum;

    AdapterStats()
      : sample_cycles(0),
        class_buffer_occupancy_sum(0),
        packed_ucie_occupancy_sum(0),
        rx_buffer_occupancy_sum(0),
        pack_size_sum(0),
        ucie_flits_sent(0),
        boundary_queue_latency_sum(0),
        boundary_queue_latency_samples(0),
        link_active_cycles(0),
        phy_ready_occupancy_sum(0)
    {
    }
  };

  FlowControlState _flow;
  AdapterStats _stats;

  FlitChannel * _local_tx_flit;
  CreditChannel * _local_tx_credit;
  FlitChannel * _local_rx_flit;
  CreditChannel * _local_rx_credit;
  UciePhyBeatChannel * _remote_tx_data;
  UcieFlowControlChannel * _remote_tx_flow;
  UciePhyBeatChannel * _remote_rx_data;
  UcieFlowControlChannel * _remote_rx_flow;

  Flit * _incoming_local_flit;
  Credit * _incoming_local_credit;
  std::deque<UciePhyBeat *> _incoming_remote_beats;
  UcieFlowControl * _incoming_remote_flow;

  Flit * _pending_local_out_flit;
  Credit * _pending_local_out_credit;
  std::deque<UciePhyBeat *> _pending_remote_out_beats;
  UcieFlowControl * _pending_remote_out_flow;

  D2DTxEngine _tx;
  UciePhyTxPipeline _phy_tx;
  D2DRxEngine _rx;

  void _ClearPendingOutputs();
  void _FreeInternalState();
  void _QueueFlowControlUpdate(bool valid_window, int free_slots,
                               const std::vector<int> & class_ready,
                               const std::vector<int> & free_slots_by_class);
  void _MaybeQueueFlowControlUpdate();
  bool _IsRemoteClassReady(int cl) const;
  void _SampleStats();
  void _TryStartSerialization();
  void _TrySendRemote();
  void _TrySendToLocalRouter();
  void _TrySendFeedback();
};
