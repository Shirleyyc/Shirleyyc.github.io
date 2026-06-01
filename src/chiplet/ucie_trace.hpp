#pragma once

#include <fstream>
#include <map>
#include <set>
#include <string>
#include <vector>

#include "config_utils.hpp"

class Flit;
class UcieFlit;

class UcieTrace {
public:
  static void Init(const Configuration & config);
  static void Finalize(bool saturated);
  static bool Enabled();

  static int NextUnitId();

  static void PacketSourceInjection(const Flit * flit, int packet_size);
  static void HeadNetworkInject(const Flit * flit);
  static void PacketDestinationDelivery(const Flit * tail, int dest, int time);
  static void TaggedFlitRetired(const Flit * flit, int dest_node);

  static void BoundaryArrival(const std::string & adapter, const Flit * flit);
  static void PackAccumulatorEntry(const std::string & adapter, const Flit * flit);
  static void PackEmit(const std::string & adapter, const UcieFlit * unit, int capacity);
  static void SchedulerEnqueue(const std::string & adapter, const UcieFlit * unit);
  static void SchedulerGrant(const std::string & adapter, const UcieFlit * unit);
  static void PhyEntry(const std::string & adapter, const UcieFlit * unit);
  static void ReassemblyEntry(const std::string & adapter, const UcieFlit * unit);
  static void ReassemblyOutput(const std::string & adapter, const UcieFlit * unit);
  static void RxqEnqueue(const std::string & adapter, const UcieFlit * unit, int occupancy,
                         bool ready_off, int overshoot);
  static void RxqDequeue(const std::string & adapter, const UcieFlit * unit, int cl, int occupancy);
  static void UnpackOutput(const std::string & adapter, const Flit * flit);
  static void ReinjectionRequest(const std::string & adapter, const Flit * flit);
  static void ReinjectionAccept(const std::string & adapter, const Flit * flit);

  static void SampleClass(const std::string & adapter, int cl, int tx_occ, int pack_occ,
                          int rxq_occ, int ready, int release_count,
                          int rx_frontend_stall, int demux_block, int hol_block);
  static void ReadyEvent(const std::string & adapter, int cl, int ready, int occupancy,
                         int event_time, int feedback_send_time, int feedback_arrival_time,
                         int off_duration, int overshoot);
  static void RxqEvent(const std::string & adapter, const std::string & event, int cl,
                       int unit_id, int occupancy, int overshoot);
  static void CountHolBlock();
  static void AddReadyOffDuration(int duration);

private:
  static bool _enabled;
  static int _sample_period;
  static int _next_unit_id;
  static long long _hol_block_count;
  static long long _ready_off_total_duration;
  static int _max_rxq_occupancy;
  static int _max_overshoot_after_ready_off;
  static bool _saturated;
  static int _tagged_class;
  static int _tagged_src;
  static int _tagged_dest;
  static std::set<int> _tagged_pids;
  static std::string _dir;
  static std::ofstream _timeseries;
  static std::ofstream _ready_events;
  static std::ofstream _rxq_events;

public:
  struct PacketRecord {
    int pid;
    int cl;
    int src;
    int dest;
    int size;
    int source_injection_time;
    int head_network_inject_time;
    int boundary_arrival_time;
    int pack_accumulator_entry_time;
    int pack_emit_time;
    int scheduler_enqueue_time;
    int scheduler_grant_time;
    int phy_entry_time;
    int rx_reassembly_entry_time;
    int rx_reassembly_output_time;
    int rxq_enqueue_time;
    int rxq_dequeue_time;
    int unpack_output_time;
    int reinjection_request_time;
    int reinjection_accept_time;
    int destination_delivery_time;
    int head_flit_id;
    bool tagged;

    PacketRecord();
  };

  struct UnitRecord {
    int id;
    std::string adapter;
    int cl;
    int payload;
    int padding;
    double utilization;
    int first_pid;
    int first_flit;
    int pack_accumulator_entry_time;
    int pack_emit_time;
    int scheduler_enqueue_time;
    int scheduler_grant_time;
    int phy_entry_time;
    int rx_reassembly_entry_time;
    int rx_reassembly_output_time;
    int rxq_enqueue_time;
    int rxq_dequeue_time;

    UnitRecord();
  };

private:
  static std::map<int, PacketRecord> _packets;
  static std::map<int, UnitRecord> _units;

  struct TaggedFlitRow {
    int flit_seq;
    int flit_id;
    int pid;
    int flit_index;
    int dest_node;
    int ctime;
    int itime;
    int atime;
  };

  static std::string _scenario;
  static int _e2e_bound_cycles;
  static int _tagged_trace_intermediate_columns;
  static std::vector<TaggedFlitRow> _tagged_flit_rows;

  static void _EnsureDir(const std::string & dir);
  static std::string _Path(const std::string & name);
  static PacketRecord & _Packet(int pid);
  static UnitRecord & _Unit(int id);
  static bool _MatchesTaggedFlow(const Flit * flit);
  static bool _IsCompleteForTaggedTrace(const PacketRecord & rec);
  static void _WritePacketRecord(std::ofstream & out, const PacketRecord & r);
  static void _TouchPayloadPackets(const UcieFlit * unit, void (*fn)(PacketRecord &, int));
  static void _WriteTaggedFlowTrace();
  static void _WritePacketTrace();
  static void _WriteUnitTrace();
  static void _WriteSummary();
  static void _Close();
};
