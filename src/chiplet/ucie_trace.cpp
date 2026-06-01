#include "ucie_trace.hpp"

#include <algorithm>
#include <cassert>
#include <cstdlib>
#include <iomanip>
#include <sstream>
#include <sys/stat.h>
#include <sys/types.h>

#include "flit.hpp"
#include "globals.hpp"
#include "ucie.hpp"

bool UcieTrace::_enabled = false;
int UcieTrace::_sample_period = 1;
int UcieTrace::_next_unit_id = 0;
long long UcieTrace::_hol_block_count = 0;
long long UcieTrace::_ready_off_total_duration = 0;
int UcieTrace::_max_rxq_occupancy = 0;
int UcieTrace::_max_overshoot_after_ready_off = 0;
bool UcieTrace::_saturated = false;
int UcieTrace::_tagged_class = -1;
int UcieTrace::_tagged_src = -1;
int UcieTrace::_tagged_dest = -1;
std::set<int> UcieTrace::_tagged_pids;
std::string UcieTrace::_dir = ".";
std::ofstream UcieTrace::_timeseries;
std::ofstream UcieTrace::_ready_events;
std::ofstream UcieTrace::_rxq_events;
std::map<int, UcieTrace::PacketRecord> UcieTrace::_packets;
std::map<int, UcieTrace::UnitRecord> UcieTrace::_units;

std::string UcieTrace::_scenario;
int UcieTrace::_e2e_bound_cycles = -1;
int UcieTrace::_tagged_trace_intermediate_columns = 1;
std::vector<UcieTrace::TaggedFlitRow> UcieTrace::_tagged_flit_rows;

UcieTrace::PacketRecord::PacketRecord()
  : pid(-1), cl(-1), src(-1), dest(-1), size(0),
    source_injection_time(-1), head_network_inject_time(-1), boundary_arrival_time(-1),
    pack_accumulator_entry_time(-1), pack_emit_time(-1),
    scheduler_enqueue_time(-1), scheduler_grant_time(-1), phy_entry_time(-1),
    rx_reassembly_entry_time(-1), rx_reassembly_output_time(-1),
    rxq_enqueue_time(-1), rxq_dequeue_time(-1), unpack_output_time(-1),
    reinjection_request_time(-1), reinjection_accept_time(-1),
    destination_delivery_time(-1), head_flit_id(-1), tagged(false)
{
}

UcieTrace::UnitRecord::UnitRecord()
  : id(-1), cl(-1), payload(0), padding(0), utilization(0.0),
    first_pid(-1), first_flit(-1), pack_accumulator_entry_time(-1),
    pack_emit_time(-1), scheduler_enqueue_time(-1), scheduler_grant_time(-1),
    phy_entry_time(-1), rx_reassembly_entry_time(-1),
    rx_reassembly_output_time(-1), rxq_enqueue_time(-1), rxq_dequeue_time(-1)
{
}

void UcieTrace::_EnsureDir(const std::string & dir)
{
  if(dir.empty() || (dir == ".")) {
    return;
  }
  mkdir(dir.c_str(), 0777);
}

std::string UcieTrace::_Path(const std::string & name)
{
  return ((_dir.empty() || (_dir == ".")) ? name : (_dir + "/" + name));
}

void UcieTrace::Init(const Configuration & config)
{
  _enabled = config.GetInt("ucie_trace_enable") != 0;
  _sample_period = std::max(1, config.GetInt("ucie_trace_sample_period"));
  _next_unit_id = 0;
  _hol_block_count = 0;
  _ready_off_total_duration = 0;
  _max_rxq_occupancy = 0;
  _max_overshoot_after_ready_off = 0;
  _saturated = false;
  _tagged_class = config.GetInt("ucie_tagged_flow_class");
  _tagged_src = config.GetInt("ucie_tagged_flow_src");
  _tagged_dest = config.GetInt("ucie_tagged_flow_dest");
  _tagged_pids.clear();
  std::vector<int> tagged_pids = config.GetIntArray("ucie_tagged_flow_pids");
  for(size_t i = 0; i < tagged_pids.size(); ++i) {
    _tagged_pids.insert(tagged_pids[i]);
  }
  _scenario = config.GetStr("ucie_tightness_scenario");
  _e2e_bound_cycles = config.GetInt("ucie_e2e_bound_cycles");
  _tagged_trace_intermediate_columns = config.GetInt("ucie_tagged_trace_intermediate_columns");
  _tagged_flit_rows.clear();
  _packets.clear();
  _units.clear();
  _dir = config.GetStr("ucie_trace_dir");
  if(_dir.empty()) {
    _dir = ".";
  }
  if(!_enabled) {
    return;
  }

  _EnsureDir(_dir);
  _timeseries.open(_Path("per_class_timeseries.csv").c_str());
  _ready_events.open(_Path("ready_events.csv").c_str());
  _rxq_events.open(_Path("rxq_events.csv").c_str());

  _timeseries << "time,adapter,class,tx_buffer_occupancy,pack_accumulator_occupancy,"
              << "rxq_occupancy,ready,rxq_release_count,rx_frontend_stall_cycles,"
              << "class_demux_blocked_cycles,hol_block_cycles\n";
  _ready_events << "time,adapter,class,ready,occupancy,feedback_send_time,"
                << "feedback_arrival_time,ready_off_duration,overshoot\n";
  _rxq_events << "time,adapter,event,class,unit_id,occupancy,overshoot\n";
}

void UcieTrace::Finalize(bool saturated)
{
  if(!_enabled) {
    return;
  }
  _saturated = saturated;
  _WritePacketTrace();
  _WriteTaggedFlowTrace();
  _WriteUnitTrace();
  _WriteSummary();
  _Close();
}

bool UcieTrace::Enabled()
{
  return _enabled;
}

int UcieTrace::NextUnitId()
{
  return _next_unit_id++;
}

UcieTrace::PacketRecord & UcieTrace::_Packet(int pid)
{
  PacketRecord & rec = _packets[pid];
  if(rec.pid < 0) {
    rec.pid = pid;
  }
  return rec;
}

UcieTrace::UnitRecord & UcieTrace::_Unit(int id)
{
  UnitRecord & rec = _units[id];
  if(rec.id < 0) {
    rec.id = id;
  }
  return rec;
}

bool UcieTrace::_MatchesTaggedFlow(const Flit * flit)
{
  if(!flit) {
    return false;
  }
  if(_tagged_pids.count(flit->pid) > 0) {
    return true;
  }
  bool selector_active = (_tagged_class >= 0) || (_tagged_src >= 0) || (_tagged_dest >= 0);
  if(!selector_active) {
    return false;
  }
  if((_tagged_class >= 0) && (flit->cl != _tagged_class)) {
    return false;
  }
  if((_tagged_src >= 0) && (flit->src != _tagged_src)) {
    return false;
  }
  int eff_dest = flit->dest;
  if(eff_dest < 0) {
    std::map<int, PacketRecord>::const_iterator it = _packets.find(flit->pid);
    if(it != _packets.end()) {
      eff_dest = it->second.dest;
    }
  }
  if((_tagged_dest >= 0) && (eff_dest != _tagged_dest)) {
    return false;
  }
  return true;
}

void UcieTrace::PacketSourceInjection(const Flit * flit, int packet_size)
{
  if(!_enabled || !flit || !flit->head) {
    return;
  }
  PacketRecord & rec = _Packet(flit->pid);
  rec.cl = flit->cl;
  rec.src = flit->src;
  rec.dest = flit->dest;
  rec.size = packet_size;
  rec.source_injection_time = flit->ctime;
  rec.head_network_inject_time = -1;
  rec.head_flit_id = flit->id;
  rec.tagged = rec.tagged || _MatchesTaggedFlow(flit);
}

void UcieTrace::HeadNetworkInject(const Flit * flit)
{
  if(!_enabled || !flit || !flit->head) {
    return;
  }
  PacketRecord & rec = _Packet(flit->pid);
  if(rec.head_network_inject_time < 0 && flit->itime >= 0) {
    rec.head_network_inject_time = flit->itime;
  }
}

void UcieTrace::PacketDestinationDelivery(const Flit * tail, int dest, int time)
{
  if(!_enabled || !tail || !tail->tail) {
    return;
  }
  PacketRecord & rec = _Packet(tail->pid);
  rec.cl = tail->cl;
  rec.dest = dest;
  rec.destination_delivery_time = time;
  rec.tagged = rec.tagged || (_tagged_pids.count(tail->pid) > 0);
}

void UcieTrace::TaggedFlitRetired(const Flit * flit, int dest_node)
{
  if(!_enabled || !flit) {
    return;
  }
  if(!_MatchesTaggedFlow(flit)) {
    return;
  }
  TaggedFlitRow row;
  row.flit_seq = static_cast<int>(_tagged_flit_rows.size());
  row.flit_id = flit->id;
  row.pid = flit->pid;
  std::map<int, PacketRecord>::const_iterator pit = _packets.find(flit->pid);
  if(pit != _packets.end() && pit->second.head_flit_id >= 0) {
    row.flit_index = flit->id - pit->second.head_flit_id;
  } else {
    row.flit_index = 0;
  }
  row.dest_node = dest_node;
  row.ctime = flit->ctime;
  row.itime = flit->itime;
  row.atime = flit->atime;
  _tagged_flit_rows.push_back(row);
}

void UcieTrace::BoundaryArrival(const std::string &, const Flit * flit)
{
  if(!_enabled || !flit) {
    return;
  }
  PacketRecord & rec = _Packet(flit->pid);
  if(rec.boundary_arrival_time < 0) {
    rec.boundary_arrival_time = GetSimTime();
  }
}

void UcieTrace::PackAccumulatorEntry(const std::string &, const Flit * flit)
{
  if(!_enabled || !flit) {
    return;
  }
  PacketRecord & rec = _Packet(flit->pid);
  if(rec.pack_accumulator_entry_time < 0) {
    rec.pack_accumulator_entry_time = GetSimTime();
  }
}

static void SetPackEmit(UcieTrace::PacketRecord & rec, int time) { if(rec.pack_emit_time < 0) rec.pack_emit_time = time; }
static void SetSchedEnq(UcieTrace::PacketRecord & rec, int time) { if(rec.scheduler_enqueue_time < 0) rec.scheduler_enqueue_time = time; }
static void SetSchedGrant(UcieTrace::PacketRecord & rec, int time) { if(rec.scheduler_grant_time < 0) rec.scheduler_grant_time = time; }
static void SetPhyEntry(UcieTrace::PacketRecord & rec, int time) { if(rec.phy_entry_time < 0) rec.phy_entry_time = time; }
static void SetReasmEntry(UcieTrace::PacketRecord & rec, int time) { if(rec.rx_reassembly_entry_time < 0) rec.rx_reassembly_entry_time = time; }
static void SetReasmOut(UcieTrace::PacketRecord & rec, int time) { if(rec.rx_reassembly_output_time < 0) rec.rx_reassembly_output_time = time; }
static void SetRxqEnq(UcieTrace::PacketRecord & rec, int time) { if(rec.rxq_enqueue_time < 0) rec.rxq_enqueue_time = time; }
static void SetRxqDeq(UcieTrace::PacketRecord & rec, int time) { if(rec.rxq_dequeue_time < 0) rec.rxq_dequeue_time = time; }

void UcieTrace::_TouchPayloadPackets(const UcieFlit * unit, void (*fn)(PacketRecord &, int))
{
  if(!unit || !fn) {
    return;
  }
  int now = GetSimTime();
  for(int i = 0; i < unit->OriginalPayloadSize(); ++i) {
    Flit * flit = unit->PayloadAt(i);
    if(flit) {
      fn(_Packet(flit->pid), now);
    }
  }
}

void UcieTrace::PackEmit(const std::string & adapter, const UcieFlit * unit, int capacity)
{
  if(!_enabled || !unit) {
    return;
  }
  UnitRecord & rec = _Unit(unit->id);
  rec.adapter = adapter;
  rec.cl = unit->cl;
  rec.payload = unit->OriginalPayloadSize();
  rec.padding = unit->padding_flits;
  rec.utilization = capacity > 0 ? static_cast<double>(rec.payload) / capacity : 0.0;
  if(rec.payload > 0) {
    Flit * first = unit->PayloadAt(0);
    if(first) {
      rec.first_pid = first->pid;
      rec.first_flit = first->id;
      rec.pack_accumulator_entry_time = _Packet(first->pid).pack_accumulator_entry_time;
    }
  }
  rec.pack_emit_time = GetSimTime();
  _TouchPayloadPackets(unit, SetPackEmit);
}

void UcieTrace::SchedulerEnqueue(const std::string & adapter, const UcieFlit * unit)
{
  if(!_enabled || !unit) return;
  UnitRecord & rec = _Unit(unit->id);
  rec.adapter = adapter;
  rec.cl = unit->cl;
  rec.scheduler_enqueue_time = GetSimTime();
  _TouchPayloadPackets(unit, SetSchedEnq);
}

void UcieTrace::SchedulerGrant(const std::string & adapter, const UcieFlit * unit)
{
  if(!_enabled || !unit) return;
  UnitRecord & rec = _Unit(unit->id);
  rec.adapter = adapter;
  rec.cl = unit->cl;
  rec.scheduler_grant_time = GetSimTime();
  _TouchPayloadPackets(unit, SetSchedGrant);
}

void UcieTrace::PhyEntry(const std::string & adapter, const UcieFlit * unit)
{
  if(!_enabled || !unit) return;
  UnitRecord & rec = _Unit(unit->id);
  rec.adapter = adapter;
  rec.cl = unit->cl;
  rec.phy_entry_time = GetSimTime();
  _TouchPayloadPackets(unit, SetPhyEntry);
}

void UcieTrace::ReassemblyEntry(const std::string & adapter, const UcieFlit * unit)
{
  if(!_enabled || !unit) return;
  UnitRecord & rec = _Unit(unit->id);
  rec.adapter = adapter;
  rec.cl = unit->cl;
  rec.rx_reassembly_entry_time = GetSimTime();
  _TouchPayloadPackets(unit, SetReasmEntry);
}

void UcieTrace::ReassemblyOutput(const std::string & adapter, const UcieFlit * unit)
{
  if(!_enabled || !unit) return;
  UnitRecord & rec = _Unit(unit->id);
  rec.adapter = adapter;
  rec.cl = unit->cl;
  rec.rx_reassembly_output_time = GetSimTime();
  _TouchPayloadPackets(unit, SetReasmOut);
}

void UcieTrace::RxqEnqueue(const std::string & adapter, const UcieFlit * unit, int occupancy,
                           bool ready_off, int overshoot)
{
  if(!_enabled || !unit) return;
  UnitRecord & rec = _Unit(unit->id);
  rec.adapter = adapter;
  rec.cl = unit->cl;
  rec.rxq_enqueue_time = GetSimTime();
  _TouchPayloadPackets(unit, SetRxqEnq);
  RxqEvent(adapter, ready_off ? "rxq_enqueue_after_ready_off" : "rxq_enqueue",
           unit->cl, unit->id, occupancy, overshoot);
}

void UcieTrace::RxqDequeue(const std::string & adapter, const UcieFlit * unit, int cl, int occupancy)
{
  if(!_enabled || !unit) return;
  UnitRecord & rec = _Unit(unit->id);
  rec.adapter = adapter;
  rec.cl = cl;
  rec.rxq_dequeue_time = GetSimTime();
  _TouchPayloadPackets(unit, SetRxqDeq);
  RxqEvent(adapter, "rxq_dequeue", cl, unit->id, occupancy, 0);
}

void UcieTrace::UnpackOutput(const std::string &, const Flit * flit)
{
  if(!_enabled || !flit) return;
  PacketRecord & rec = _Packet(flit->pid);
  if(rec.unpack_output_time < 0) rec.unpack_output_time = GetSimTime();
}

void UcieTrace::ReinjectionRequest(const std::string &, const Flit * flit)
{
  if(!_enabled || !flit) return;
  PacketRecord & rec = _Packet(flit->pid);
  if(rec.reinjection_request_time < 0) rec.reinjection_request_time = GetSimTime();
}

void UcieTrace::ReinjectionAccept(const std::string &, const Flit * flit)
{
  if(!_enabled || !flit) return;
  PacketRecord & rec = _Packet(flit->pid);
  if(rec.reinjection_accept_time < 0) rec.reinjection_accept_time = GetSimTime();
}

void UcieTrace::SampleClass(const std::string & adapter, int cl, int tx_occ, int pack_occ,
                            int rxq_occ, int ready, int release_count,
                            int rx_frontend_stall, int demux_block, int hol_block)
{
  if(!_enabled || !_timeseries || ((GetSimTime() % _sample_period) != 0)) {
    return;
  }
  _timeseries << GetSimTime() << "," << adapter << "," << cl << ","
              << tx_occ << "," << pack_occ << "," << rxq_occ << "," << ready << ","
              << release_count << "," << rx_frontend_stall << ","
              << demux_block << "," << hol_block << "\n";
}

void UcieTrace::ReadyEvent(const std::string & adapter, int cl, int ready, int occupancy,
                           int event_time, int feedback_send_time, int feedback_arrival_time,
                           int off_duration, int overshoot)
{
  if(!_enabled || !_ready_events) return;
  _ready_events << event_time << "," << adapter << "," << cl << ","
                << ready << "," << occupancy << "," << feedback_send_time << ","
                << feedback_arrival_time << "," << off_duration << ","
                << overshoot << "\n";
}

void UcieTrace::RxqEvent(const std::string & adapter, const std::string & event, int cl,
                         int unit_id, int occupancy, int overshoot)
{
  if(!_enabled || !_rxq_events) return;
  _max_rxq_occupancy = std::max(_max_rxq_occupancy, occupancy);
  _max_overshoot_after_ready_off = std::max(_max_overshoot_after_ready_off, overshoot);
  _rxq_events << GetSimTime() << "," << adapter << "," << event << ","
              << cl << "," << unit_id << "," << occupancy << "," << overshoot << "\n";
}

void UcieTrace::CountHolBlock()
{
  if(_enabled) ++_hol_block_count;
}

void UcieTrace::AddReadyOffDuration(int duration)
{
  if(_enabled && (duration > 0)) _ready_off_total_duration += duration;
}

static int Delay(int a, int b) { return (a >= 0 && b >= 0) ? (b - a) : -1; }

bool UcieTrace::_IsCompleteForTaggedTrace(const PacketRecord & rec)
{
  return rec.source_injection_time >= 0 &&
         rec.boundary_arrival_time >= 0 &&
         rec.pack_accumulator_entry_time >= 0 &&
         rec.pack_emit_time >= 0 &&
         rec.scheduler_enqueue_time >= 0 &&
         rec.scheduler_grant_time >= 0 &&
         rec.rxq_enqueue_time >= 0 &&
         rec.rxq_dequeue_time >= 0 &&
         rec.reinjection_accept_time >= 0 &&
         rec.destination_delivery_time >= 0;
}

void UcieTrace::_WritePacketRecord(std::ofstream & out, const PacketRecord & r)
{
  int source_noc = Delay(r.source_injection_time, r.boundary_arrival_time);
  int injection_queue = Delay(r.source_injection_time, r.head_network_inject_time);
  int noc_to_boundary = Delay(r.head_network_inject_time, r.boundary_arrival_time);
  int packetization = Delay(r.pack_accumulator_entry_time, r.pack_emit_time);
  int scheduler = Delay(r.scheduler_enqueue_time, r.scheduler_grant_time);
  int link_rx_front = Delay(r.scheduler_grant_time, r.rxq_enqueue_time);
  int rxq_release = Delay(r.rxq_enqueue_time, r.reinjection_accept_time);
  int destination_noc = Delay(r.reinjection_accept_time, r.destination_delivery_time);
  int e2e = Delay(r.source_injection_time, r.destination_delivery_time);

  out << r.pid << "," << r.cl << "," << r.src << "," << r.dest << "," << r.size << ","
      << r.source_injection_time << "," << r.boundary_arrival_time << ","
      << r.pack_accumulator_entry_time << "," << r.pack_emit_time << ","
      << r.scheduler_enqueue_time << "," << r.scheduler_grant_time << ","
      << r.phy_entry_time << "," << r.rx_reassembly_entry_time << ","
      << r.rx_reassembly_output_time << "," << r.rxq_enqueue_time << ","
      << r.rxq_dequeue_time << "," << r.unpack_output_time << ","
      << r.reinjection_request_time << "," << r.reinjection_accept_time << ","
      << r.destination_delivery_time << ","
      << source_noc << "," << injection_queue << "," << noc_to_boundary << ","
      << packetization << "," << scheduler << ","
      << link_rx_front << "," << rxq_release << "," << destination_noc << ","
      << e2e << "\n";
}

void UcieTrace::_WritePacketTrace()
{
  std::ofstream out(_Path("per_packet_trace.csv").c_str());
  out << "pid,class,src,dest,size,source_injection_time,boundary_arrival_time,"
      << "pack_accumulator_entry_time,pack_emit_time,scheduler_enqueue_time,"
      << "scheduler_grant_time,phy_entry_time,rx_reassembly_entry_time,"
      << "rx_reassembly_output_time,rxq_enqueue_time,rxq_dequeue_time,"
      << "unpack_output_time,reinjection_request_time,reinjection_accept_time,"
      << "destination_delivery_time,source_noc_delay,injection_queue_cycles,"
      << "noc_to_boundary_cycles,packetization_delay,"
      << "scheduler_delay,link_rx_front_delay,rxq_release_delay,"
      << "destination_noc_delay,end_to_end_delay\n";
  for(std::map<int, PacketRecord>::const_iterator it = _packets.begin();
      it != _packets.end(); ++it) {
    _WritePacketRecord(out, it->second);
  }
}

void UcieTrace::_WriteTaggedFlowTrace()
{
  std::ofstream out(_Path("tagged_flow_trace.csv").c_str());
  out << "scenario,tagged_flit_seq,flit_id,pid,flit_index_in_packet,class,src,dest,"
      << "dest_node,packet_size,ctime,itime,atime,flit_e2e_cycles,network_latency_cycles,"
      << "source_queue_cycles,packet_end_to_end_delay";
  if(_tagged_trace_intermediate_columns) {
    out << ",source_injection_time,boundary_arrival_time,pack_accumulator_entry_time,"
           "pack_emit_time,scheduler_enqueue_time,scheduler_grant_time,phy_entry_time,"
           "rx_reassembly_entry_time,rx_reassembly_output_time,rxq_enqueue_time,"
           "rxq_dequeue_time,unpack_output_time,reinjection_request_time,"
           "reinjection_accept_time,destination_delivery_time,source_noc_delay,"
           "injection_queue_cycles,noc_to_boundary_cycles,packetization_delay,"
           "scheduler_delay,link_rx_front_delay,rxq_release_delay,"
           "destination_noc_delay,end_to_end_delay\n";
  } else {
    out << "\n";
  }

  for(size_t i = 0; i < _tagged_flit_rows.size(); ++i) {
    const TaggedFlitRow & tr = _tagged_flit_rows[i];
    std::map<int, PacketRecord>::const_iterator pit = _packets.find(tr.pid);
    PacketRecord const * rp = (pit != _packets.end()) ? &pit->second : NULL;
    PacketRecord blank;
    const PacketRecord & r = rp ? *rp : blank;
    int flit_e2e = (tr.ctime >= 0 && tr.atime >= 0) ? (tr.atime - tr.ctime) : -1;
    int net_lat = (tr.itime >= 0 && tr.atime >= 0) ? (tr.atime - tr.itime) : -1;
    int src_q = (tr.ctime >= 0 && tr.itime >= 0) ? (tr.itime - tr.ctime) : -1;
    int pkt_e2e = Delay(r.source_injection_time, r.destination_delivery_time);

    out << _scenario << "," << tr.flit_seq << "," << tr.flit_id << "," << tr.pid << ","
        << tr.flit_index << ",";
    if(rp) {
      out << r.cl << "," << r.src << "," << r.dest << ",";
    } else {
      out << ",,,";
    }
    out << tr.dest_node << ",";
    if(rp) {
      out << r.size << ",";
    } else {
      out << ",";
    }
    out << tr.ctime << "," << tr.itime << "," << tr.atime << ","
        << flit_e2e << "," << net_lat << "," << src_q << "," << pkt_e2e;

    if(_tagged_trace_intermediate_columns) {
      out << ",";
      if(rp) {
        out << r.source_injection_time << "," << r.boundary_arrival_time << ","
            << r.pack_accumulator_entry_time << "," << r.pack_emit_time << ","
            << r.scheduler_enqueue_time << "," << r.scheduler_grant_time << ","
            << r.phy_entry_time << "," << r.rx_reassembly_entry_time << ","
            << r.rx_reassembly_output_time << "," << r.rxq_enqueue_time << ","
            << r.rxq_dequeue_time << "," << r.unpack_output_time << ","
            << r.reinjection_request_time << "," << r.reinjection_accept_time << ","
            << r.destination_delivery_time << ",";
        int sn = Delay(r.source_injection_time, r.boundary_arrival_time);
        int inj_q = Delay(r.source_injection_time, r.head_network_inject_time);
        int noc_b = Delay(r.head_network_inject_time, r.boundary_arrival_time);
        int pk = Delay(r.pack_accumulator_entry_time, r.pack_emit_time);
        int sc = Delay(r.scheduler_enqueue_time, r.scheduler_grant_time);
        int lr = Delay(r.scheduler_grant_time, r.rxq_enqueue_time);
        int rx = Delay(r.rxq_enqueue_time, r.reinjection_accept_time);
        int dn = Delay(r.reinjection_accept_time, r.destination_delivery_time);
        int e2e = Delay(r.source_injection_time, r.destination_delivery_time);
        out << sn << "," << inj_q << "," << noc_b << "," << pk << "," << sc << "," << lr << ","
            << rx << "," << dn << "," << e2e;
      } else {
        for(int k = 0; k < 24; ++k) {
          out << (k ? "," : "") << "-1";
        }
      }
    }
    out << "\n";
  }
}

void UcieTrace::_WriteUnitTrace()
{
  std::ofstream out(_Path("formatted_unit_trace.csv").c_str());
  out << "unit_id,adapter,class,payload_flits,padding_flits,payload_utilization,"
      << "first_pid,first_flit,pack_accumulator_entry_time,pack_emit_time,"
      << "scheduler_enqueue_time,scheduler_grant_time,phy_entry_time,"
      << "rx_reassembly_entry_time,rx_reassembly_output_time,rxq_enqueue_time,"
      << "rxq_dequeue_time\n";
  out << std::setprecision(6);
  for(std::map<int, UnitRecord>::const_iterator it = _units.begin();
      it != _units.end(); ++it) {
    const UnitRecord & r = it->second;
    out << r.id << "," << r.adapter << "," << r.cl << "," << r.payload << ","
        << r.padding << "," << r.utilization << "," << r.first_pid << ","
        << r.first_flit << "," << r.pack_accumulator_entry_time << ","
        << r.pack_emit_time << "," << r.scheduler_enqueue_time << ","
        << r.scheduler_grant_time << "," << r.phy_entry_time << ","
        << r.rx_reassembly_entry_time << "," << r.rx_reassembly_output_time << ","
        << r.rxq_enqueue_time << "," << r.rxq_dequeue_time << "\n";
  }
}

void UcieTrace::_WriteSummary()
{
  int max_packetization = -1;
  int max_scheduler = -1;
  int max_rxq = -1;
  int max_e2e = -1;
  int tagged_count = 0;
  int tagged_max_source_noc = -1;
  int tagged_max_packetization = -1;
  int tagged_max_scheduler = -1;
  int tagged_max_link_rx_front = -1;
  int tagged_max_rxq_release = -1;
  int tagged_max_destination_noc = -1;
  int tagged_max_e2e = -1;
  std::map<int, int> max_e2e_by_class;
  double util_sum = 0.0;
  int util_count = 0;
  int completed = 0;

  for(std::map<int, PacketRecord>::const_iterator it = _packets.begin();
      it != _packets.end(); ++it) {
    const PacketRecord & r = it->second;
    max_packetization = std::max(max_packetization, Delay(r.pack_accumulator_entry_time, r.pack_emit_time));
    max_scheduler = std::max(max_scheduler, Delay(r.scheduler_enqueue_time, r.scheduler_grant_time));
    max_rxq = std::max(max_rxq, Delay(r.rxq_enqueue_time, r.rxq_dequeue_time));
    int e2e = Delay(r.source_injection_time, r.destination_delivery_time);
    max_e2e = std::max(max_e2e, e2e);
    if(e2e >= 0) {
      std::map<int, int>::iterator cls = max_e2e_by_class.find(r.cl);
      if((cls == max_e2e_by_class.end()) || (cls->second < e2e)) {
        max_e2e_by_class[r.cl] = e2e;
      }
    }
    if(e2e >= 0) ++completed;
    if(r.tagged && _IsCompleteForTaggedTrace(r)) {
      ++tagged_count;
      tagged_max_source_noc = std::max(tagged_max_source_noc,
                                       Delay(r.source_injection_time, r.boundary_arrival_time));
      tagged_max_packetization = std::max(tagged_max_packetization,
                                          Delay(r.pack_accumulator_entry_time, r.pack_emit_time));
      tagged_max_scheduler = std::max(tagged_max_scheduler,
                                      Delay(r.scheduler_enqueue_time, r.scheduler_grant_time));
      tagged_max_link_rx_front = std::max(tagged_max_link_rx_front,
                                          Delay(r.scheduler_grant_time, r.rxq_enqueue_time));
      tagged_max_rxq_release = std::max(tagged_max_rxq_release,
                                        Delay(r.rxq_enqueue_time, r.reinjection_accept_time));
      tagged_max_destination_noc = std::max(tagged_max_destination_noc,
                                            Delay(r.reinjection_accept_time, r.destination_delivery_time));
      tagged_max_e2e = std::max(tagged_max_e2e, e2e);
    }
  }
  for(std::map<int, UnitRecord>::const_iterator it = _units.begin();
      it != _units.end(); ++it) {
    util_sum += it->second.utilization;
    ++util_count;
  }

  std::ofstream out(_Path("summary_metrics.csv").c_str());
  out << "metric,value\n";
  out << "max_packetization_delay," << max_packetization << "\n";
  out << "max_scheduler_delay," << max_scheduler << "\n";
  out << "max_rxq_waiting_release_delay," << max_rxq << "\n";
  out << "max_end_to_end_delay," << max_e2e << "\n";
  for(std::map<int, int>::const_iterator it = max_e2e_by_class.begin();
      it != max_e2e_by_class.end(); ++it) {
    out << "max_end_to_end_delay_class_" << it->first << "," << it->second << "\n";
  }
  out << "max_rxq_occupancy," << _max_rxq_occupancy << "\n";
  out << "max_overshoot_after_ready_off," << _max_overshoot_after_ready_off << "\n";
  out << "hol_blocking_event_count," << _hol_block_count << "\n";
  out << "ready_off_total_duration," << _ready_off_total_duration << "\n";
  out << "tagged_packet_count," << tagged_count << "\n";
  out << "tagged_max_source_noc_delay," << tagged_max_source_noc << "\n";
  out << "tagged_max_packetization_delay," << tagged_max_packetization << "\n";
  out << "tagged_max_scheduler_delay," << tagged_max_scheduler << "\n";
  out << "tagged_max_link_rx_front_delay," << tagged_max_link_rx_front << "\n";
  out << "tagged_max_rxq_release_delay," << tagged_max_rxq_release << "\n";
  out << "tagged_max_destination_noc_delay," << tagged_max_destination_noc << "\n";
  out << "tagged_max_end_to_end_delay," << tagged_max_e2e << "\n";
  out << "average_payload_utilization," << (util_count ? util_sum / util_count : 0.0) << "\n";
  out << "throughput_completed_packets," << completed << "\n";
  out << "saturation_indication," << (_saturated ? 1 : 0) << "\n";
}

void UcieTrace::_Close()
{
  if(_timeseries.is_open()) _timeseries.close();
  if(_ready_events.is_open()) _ready_events.close();
  if(_rxq_events.is_open()) _rxq_events.close();
}
