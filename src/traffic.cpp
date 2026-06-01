// $Id$

/*
 Copyright (c) 2007-2015, Trustees of The Leland Stanford Junior University
 All rights reserved.

 Redistribution and use in source and binary forms, with or without
 modification, are permitted provided that the following conditions are met:

 Redistributions of source code must retain the above copyright notice, this 
 list of conditions and the following disclaimer.
 Redistributions in binary form must reproduce the above copyright notice, this
 list of conditions and the following disclaimer in the documentation and/or
 other materials provided with the distribution.

 THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND
 ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
 WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE 
 DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE LIABLE FOR
 ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES
 (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES;
 LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON
 ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
 (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
 SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
*/

#include <iostream>
#include <sstream>
#include <ctime>
#include <map>
#include "random_utils.hpp"
#include "traffic.hpp"

namespace {

struct GlobalChipletDesc {
  int coord_x;
  int coord_y;
  int mesh_size_x;
  int mesh_size_y;
  int nodes_per_router;
};

}  // namespace

TrafficPattern::TrafficPattern(int nodes)
: _nodes(nodes)
{
  if(nodes <= 0) {
    cout << "Error: Traffic patterns require at least one node." << endl;
    exit(-1);
  }
}

void TrafficPattern::reset()
{

}

TrafficPattern * TrafficPattern::New(string const & pattern, int nodes, 
				     Configuration const * const config)
{
  string pattern_name;
  string param_str;
  size_t left = pattern.find_first_of('(');
  if(left == string::npos) {
    pattern_name = pattern;
  } else {
    pattern_name = pattern.substr(0, left);
    size_t right = pattern.find_last_of(')');
    if(right == string::npos) {
      param_str = pattern.substr(left+1);
    } else {
      param_str = pattern.substr(left+1, right-left-1);
    }
  }
  vector<string> params = tokenize_str(param_str);
  
  TrafficPattern * result = NULL;
  if(pattern_name == "bitcomp") {
    result = new BitCompTrafficPattern(nodes);
  } else if(pattern_name == "global_bitcomp") {
    if(!config) {
      cout << "Error: global_bitcomp requires configuration context." << endl;
      exit(-1);
    }
    result = new GlobalBitCompTrafficPattern(nodes, config);
  } else if(pattern_name == "transpose") {
    result = new TransposeTrafficPattern(nodes);
  } else if(pattern_name == "global_transpose") {
    if(!config) {
      cout << "Error: global_transpose requires configuration context." << endl;
      exit(-1);
    }
    result = new GlobalTransposeTrafficPattern(nodes, config);
  } else if(pattern_name == "bitrev") {
    result = new BitRevTrafficPattern(nodes);
  } else if(pattern_name == "global_bitrev") {
    if(!config) {
      cout << "Error: global_bitrev requires configuration context." << endl;
      exit(-1);
    }
    result = new GlobalBitRevTrafficPattern(nodes, config);
  } else if(pattern_name == "shuffle") {
    result = new ShuffleTrafficPattern(nodes);
  } else if(pattern_name == "global_shuffle") {
    if(!config) {
      cout << "Error: global_shuffle requires configuration context." << endl;
      exit(-1);
    }
    result = new GlobalShuffleTrafficPattern(nodes, config);
  } else if(pattern_name == "randperm") {
    int perm_seed = -1;
    if(params.empty()) {
      if(config) {
	if(config->GetStr("perm_seed") == "time") {
	  perm_seed = int(time(NULL));
	  cout << "SEED: perm_seed=" << perm_seed << endl;
	} else {
	  perm_seed = config->GetInt("perm_seed");
	}
      } else {
	cout << "Error: Missing parameter for random permutation traffic pattern: " << pattern << endl;
	exit(-1);
      }
    } else {
      perm_seed = atoi(params[0].c_str());
    }
    result = new RandomPermutationTrafficPattern(nodes, perm_seed);
  } else if(pattern_name == "uniform") {
    result = new UniformRandomTrafficPattern(nodes);
  } else if(pattern_name == "background") {
    vector<int> excludes = tokenize_int(params[0]);
    result = new UniformBackgroundTrafficPattern(nodes, excludes);
  } else if(pattern_name == "diagonal") {
    result = new DiagonalTrafficPattern(nodes);
  } else if(pattern_name == "asymmetric") {
    result = new AsymmetricTrafficPattern(nodes);
  } else if(pattern_name == "taper64") {
    result = new Taper64TrafficPattern(nodes);
  } else if(pattern_name == "bad_dragon") {
    bool missing_params = false;
    int k = -1;
    if(params.size() < 1) {
      if(config) {
	k = config->GetInt("k");
      } else {
	missing_params = true;
      }
    } else {
      k = atoi(params[0].c_str());
    }
    int n = -1;
    if(params.size() < 2) {
      if(config) {
	n = config->GetInt("n");
      } else {
	missing_params = true;
      }
    } else {
      n = atoi(params[1].c_str());
    }
    if(missing_params) {
      cout << "Error: Missing parameters for dragonfly bad permutation traffic pattern: " << pattern << endl;
      exit(-1);
    }
    result = new BadPermDFlyTrafficPattern(nodes, k, n);
  } else if((pattern_name == "tornado") || (pattern_name == "neighbor") ||
	    (pattern_name == "badperm_yarc")) {
    bool missing_params = false;
    int k = -1;
    if(params.size() < 1) {
      if(config) {
	k = config->GetInt("k");
      } else {
	missing_params = true;
      }
    } else {
      k = atoi(params[0].c_str());
    }
    int n = -1;
    if(params.size() < 2) {
      if(config) {
	n = config->GetInt("n");
      } else {
	missing_params = true;
      }
    } else {
      n = atoi(params[1].c_str());
    }
    int xr = -1;
    if(params.size() < 3) {
      if(config) {
	xr = config->GetInt("xr");
      } else {
	missing_params = true;
      }
    } else {
      xr = atoi(params[2].c_str());
    }
    if(missing_params) {
      cout << "Error: Missing parameters for digit permutation traffic pattern: " << pattern << endl;
      exit(-1);
    }
    if(pattern_name == "tornado") {
      result = new TornadoTrafficPattern(nodes, k, n, xr);
    } else if(pattern_name == "neighbor") {
      result = new NeighborTrafficPattern(nodes, k, n, xr);
    } else if(pattern_name == "badperm_yarc") {
      result = new BadPermYarcTrafficPattern(nodes, k, n, xr);
    }
  } else if(pattern_name == "hotspot") {
    if(params.empty()) {
      params.push_back("-1");
    } 
    vector<int> hotspots = tokenize_int(params[0]);
    for(size_t i = 0; i < hotspots.size(); ++i) {
      if(hotspots[i] < 0) {
	hotspots[i] = RandomInt(nodes - 1);
      }
    }
    vector<int> rates;
    if(params.size() >= 2) {
      rates = tokenize_int(params[1]);
      rates.resize(hotspots.size(), rates.back());
    } else {
      rates.resize(hotspots.size(), 1);
    }
    result = new HotSpotTrafficPattern(nodes, hotspots, rates);
  } else if(pattern_name == "fixed_pair") {
    if(params.size() < 2) {
      cout << "Error: fixed_pair requires source and destination parameters: "
           << pattern << endl;
      exit(-1);
    }
    int src = atoi(params[0].c_str());
    int dst = atoi(params[1].c_str());
    result = new FixedPairTrafficPattern(nodes, src, dst);
  } else if(pattern_name == "axi4_remote_uniform") {
    int num_chiplets = -1;
    if(params.size() >= 1) {
      num_chiplets = atoi(params[0].c_str());
    } else if(config) {
      num_chiplets = config->GetInt("axi4_num_chiplets");
    }

    int nodes_per_chiplet = -1;
    if(params.size() >= 2) {
      nodes_per_chiplet = atoi(params[1].c_str());
    } else if(config) {
      nodes_per_chiplet = config->GetInt("axi4_nodes_per_chiplet");
    }

    if((num_chiplets <= 1) || (nodes_per_chiplet <= 0)) {
      cout << "Error: axi4_remote_uniform requires valid "
           << "axi4_num_chiplets (>1) and axi4_nodes_per_chiplet (>0): "
           << pattern << endl;
      exit(-1);
    }

    result = new AXI4RemoteUniformTrafficPattern(nodes, num_chiplets,
                                                 nodes_per_chiplet);
  } else if(pattern_name == "traffic_AXI4") {
    result = new AXI4TrafficPattern(nodes);
  } else {
    cout << "Error: Unknown traffic pattern: " << pattern << endl;
    exit(-1);
  }
  return result;
}

PermutationTrafficPattern::PermutationTrafficPattern(int nodes)
  : TrafficPattern(nodes)
{
  
}

BitPermutationTrafficPattern::BitPermutationTrafficPattern(int nodes)
  : PermutationTrafficPattern(nodes)
{
  if((nodes & -nodes) != nodes) {
    cout << "Error: Bit permutation traffic patterns require the number of "
	 << "nodes to be a power of two." << endl;
    exit(-1);
  }
}

BitCompTrafficPattern::BitCompTrafficPattern(int nodes)
  : BitPermutationTrafficPattern(nodes)
{
  
}

int BitCompTrafficPattern::dest(int source)
{
  assert((source >= 0) && (source < _nodes));
  int const mask = _nodes - 1;
  return ~source & mask;
}

TransposeTrafficPattern::TransposeTrafficPattern(int nodes)
  : BitPermutationTrafficPattern(nodes), _shift(0)
{
  while(nodes >>= 1) {
    ++_shift;
  }
  if(_shift % 2) {
    cout << "Error: Transpose traffic pattern requires the number of nodes to "
	 << "be an even power of two." << endl;
    exit(-1);
  }
  _shift >>= 1;
}

int TransposeTrafficPattern::dest(int source)
{
  assert((source >= 0) && (source < _nodes));
  int const mask_lo = (1 << _shift) - 1;
  int const mask_hi = mask_lo << _shift;
  return (((source >> _shift) & mask_lo) | ((source << _shift) & mask_hi));
}

BitRevTrafficPattern::BitRevTrafficPattern(int nodes)
  : BitPermutationTrafficPattern(nodes)
{
  
}

int BitRevTrafficPattern::dest(int source)
{
  assert((source >= 0) && (source < _nodes));
  int result = 0;
  for(int n = _nodes; n > 1; n >>= 1) {
    result = (result << 1) | (source % 2);
    source >>= 1;
  }
  return result;
}

ShuffleTrafficPattern::ShuffleTrafficPattern(int nodes)
  : BitPermutationTrafficPattern(nodes)
{

}

int ShuffleTrafficPattern::dest(int source)
{
  assert((source >= 0) && (source < _nodes));
  int const shifted = source << 1;
  return ((shifted & (_nodes - 1)) | bool(shifted & _nodes));
}

GlobalPermutationTrafficPattern::GlobalPermutationTrafficPattern(
    int nodes, Configuration const * const config)
  : PermutationTrafficPattern(nodes)
{
  _BuildGlobalMappings(config);
}

int GlobalPermutationTrafficPattern::_GlobalSource(int source) const
{
  assert((source >= 0) && (source < _nodes));
  assert(_node_to_global[source] >= 0);
  return _node_to_global[source];
}

int GlobalPermutationTrafficPattern::_NodeFromGlobal(int global_dest) const
{
  assert((global_dest >= 0) && (global_dest < _nodes));
  assert(_global_to_node[global_dest] >= 0);
  return _global_to_node[global_dest];
}

void GlobalPermutationTrafficPattern::_BuildGlobalMappings(
    Configuration const * const config)
{
  if(!config) {
    cout << "Error: global_* traffic patterns require configuration." << endl;
    exit(-1);
  }

  _node_to_global.assign(_nodes, -1);
  _global_to_node.assign(_nodes, -1);

  string const topology = config->GetStr("topology");
  if(topology == "mesh") {
    int const k = config->GetInt("k");
    int const n = config->GetInt("n");
    int c = 1;
    try {
      c = config->GetInt("c");
    } catch(...) {
    }

    if((n != 2) || (c != 1) || (k * k != _nodes)) {
      cout << "Error: global_* traffic patterns currently require a 2D mesh "
           << "with c=1." << endl;
      exit(-1);
    }

    for(int id = 0; id < _nodes; ++id) {
      _node_to_global[id] = id;
      _global_to_node[id] = id;
    }
    return;
  }

  if(topology == "chipletnet") {
    vector<string> chiplet_files = config->GetStrArray("chiplet_config_files");
    if(chiplet_files.empty()) {
      cout << "Error: global_* traffic patterns currently require explicit "
           << "chiplet_config_files for chipletnet." << endl;
      exit(-1);
    }

    vector<GlobalChipletDesc> chiplets;
    chiplets.reserve(chiplet_files.size());

    int local_mesh_x = -1;
    int local_mesh_y = -1;
    int max_coord_x = -1;
    int max_coord_y = -1;

    for(size_t i = 0; i < chiplet_files.size(); ++i) {
      Configuration chiplet_cfg;
      chiplet_cfg.ParseFile(chiplet_files[i]);

      GlobalChipletDesc desc;
      desc.coord_x = chiplet_cfg.GetInt("coord_x");
      desc.coord_y = chiplet_cfg.GetInt("coord_y");
      desc.mesh_size_x = chiplet_cfg.GetInt("mesh_size_x");
      desc.mesh_size_y = chiplet_cfg.GetInt("mesh_size_y");
      desc.nodes_per_router = chiplet_cfg.GetInt("nodes_per_router");

      if(desc.nodes_per_router != 1) {
        cout << "Error: global_* traffic patterns currently require "
             << "nodes_per_router=1 in chiplet configs." << endl;
        exit(-1);
      }

      if(local_mesh_x < 0) {
        local_mesh_x = desc.mesh_size_x;
        local_mesh_y = desc.mesh_size_y;
      } else if((local_mesh_x != desc.mesh_size_x) ||
                (local_mesh_y != desc.mesh_size_y)) {
        cout << "Error: global_* traffic patterns currently require all "
             << "chiplets to share the same local mesh dimensions." << endl;
        exit(-1);
      }

      if(desc.coord_x < 0 || desc.coord_y < 0) {
        cout << "Error: global_* traffic patterns require non-negative "
             << "chiplet coord_x/coord_y." << endl;
        exit(-1);
      }

      max_coord_x = max(max_coord_x, desc.coord_x);
      max_coord_y = max(max_coord_y, desc.coord_y);
      chiplets.push_back(desc);
    }

    int const global_w = (max_coord_x + 1) * local_mesh_x;
    int const global_h = (max_coord_y + 1) * local_mesh_y;
    if(global_w * global_h != _nodes) {
      cout << "Error: global_* traffic patterns require the explicit chiplet "
           << "layout to form a dense rectangular logical plane." << endl;
      exit(-1);
    }

    int node_base = 0;
    for(size_t c = 0; c < chiplets.size(); ++c) {
      GlobalChipletDesc const & desc = chiplets[c];
      for(int y = 0; y < desc.mesh_size_y; ++y) {
        for(int x = 0; x < desc.mesh_size_x; ++x) {
          int const node_id = node_base + y * desc.mesh_size_x + x;
          int const global_x = desc.coord_x * desc.mesh_size_x + x;
          int const global_y = desc.coord_y * desc.mesh_size_y + y;
          int const global_id = global_y * global_w + global_x;
          _node_to_global[node_id] = global_id;
          _global_to_node[global_id] = node_id;
        }
      }
      node_base += desc.mesh_size_x * desc.mesh_size_y * desc.nodes_per_router;
    }

    for(int i = 0; i < _nodes; ++i) {
      if((_node_to_global[i] < 0) || (_global_to_node[i] < 0)) {
        cout << "Error: global_* traffic mapping failed to cover all nodes."
             << endl;
        exit(-1);
      }
    }
    return;
  }

  cout << "Error: global_* traffic patterns currently support only mesh and "
       << "explicit chipletnet topologies." << endl;
  exit(-1);
}

GlobalBitCompTrafficPattern::GlobalBitCompTrafficPattern(
    int nodes, Configuration const * const config)
  : GlobalPermutationTrafficPattern(nodes, config)
{
}

int GlobalBitCompTrafficPattern::dest(int source)
{
  int const global_source = _GlobalSource(source);
  int const global_dest = ~global_source & (_nodes - 1);
  return _NodeFromGlobal(global_dest);
}

GlobalTransposeTrafficPattern::GlobalTransposeTrafficPattern(
    int nodes, Configuration const * const config)
  : GlobalPermutationTrafficPattern(nodes, config), _shift(0)
{
  while(nodes >>= 1) {
    ++_shift;
  }
  if(_shift % 2) {
    cout << "Error: global_transpose requires the number of nodes to be an "
         << "even power of two." << endl;
    exit(-1);
  }
  _shift >>= 1;
}

int GlobalTransposeTrafficPattern::dest(int source)
{
  int const global_source = _GlobalSource(source);
  int const mask_lo = (1 << _shift) - 1;
  int const mask_hi = mask_lo << _shift;
  int const global_dest =
      (((global_source >> _shift) & mask_lo) |
       ((global_source << _shift) & mask_hi));
  return _NodeFromGlobal(global_dest);
}

GlobalBitRevTrafficPattern::GlobalBitRevTrafficPattern(
    int nodes, Configuration const * const config)
  : GlobalPermutationTrafficPattern(nodes, config)
{
}

int GlobalBitRevTrafficPattern::dest(int source)
{
  int global_source = _GlobalSource(source);
  int result = 0;
  for(int n = _nodes; n > 1; n >>= 1) {
    result = (result << 1) | (global_source % 2);
    global_source >>= 1;
  }
  return _NodeFromGlobal(result);
}

GlobalShuffleTrafficPattern::GlobalShuffleTrafficPattern(
    int nodes, Configuration const * const config)
  : GlobalPermutationTrafficPattern(nodes, config)
{
}

int GlobalShuffleTrafficPattern::dest(int source)
{
  int const global_source = _GlobalSource(source);
  int const shifted = global_source << 1;
  int const global_dest =
      ((shifted & (_nodes - 1)) | bool(shifted & _nodes));
  return _NodeFromGlobal(global_dest);
}

DigitPermutationTrafficPattern::DigitPermutationTrafficPattern(int nodes, int k,
							       int n, int xr)
  : PermutationTrafficPattern(nodes), _k(k), _n(n), _xr(xr)
{
  
}

TornadoTrafficPattern::TornadoTrafficPattern(int nodes, int k, int n, int xr)
  : DigitPermutationTrafficPattern(nodes, k, n, xr)
{

}

int TornadoTrafficPattern::dest(int source)
{
  assert((source >= 0) && (source < _nodes));

  int offset = 1;
  int result = 0;

  for(int n = 0; n < _n; ++n) {
    result += offset *
      (((source / offset) % (_xr * _k) + ((_xr * _k + 1) / 2 - 1)) % (_xr * _k));
    offset *= (_xr * _k);
  }
  return result;
}

NeighborTrafficPattern::NeighborTrafficPattern(int nodes, int k, int n, int xr)
  : DigitPermutationTrafficPattern(nodes, k, n, xr)
{

}

int NeighborTrafficPattern::dest(int source)
{
  assert((source >= 0) && (source < _nodes));

  int offset = 1;
  int result = 0;
  
  for(int n = 0; n < _n; ++n) {
    result += offset *
      (((source / offset) % (_xr * _k) + 1) % (_xr * _k));
    offset *= (_xr * _k);
  }
  return result;
}

RandomPermutationTrafficPattern::RandomPermutationTrafficPattern(int nodes, 
								 int seed)
  : TrafficPattern(nodes)
{
  _dest.resize(nodes);
  randomize(seed);
}

void RandomPermutationTrafficPattern::randomize(int seed)
{
  vector<long> save_x;
  vector<double> save_u;
  SaveRandomState(save_x, save_u);
  RandomSeed(seed);

  _dest.assign(_nodes, -1);

  for(int i = 0; i < _nodes; ++i) {
    int ind = RandomInt(_nodes - 1 - i);

    int j = 0;
    int cnt = 0;
    while((cnt < ind) || (_dest[j] != -1)) {
      if(_dest[j] == -1) {
	++cnt;
      }
      ++j;
      assert(j < _nodes);
    }

    _dest[j] = i;
  }

  RestoreRandomState(save_x, save_u); 
}

int RandomPermutationTrafficPattern::dest(int source)
{
  assert((source >= 0) && (source < _nodes));
  assert((_dest[source] >= 0) && (_dest[source] < _nodes));
  return _dest[source];
}

RandomTrafficPattern::RandomTrafficPattern(int nodes)
  : TrafficPattern(nodes)
{

}

UniformRandomTrafficPattern::UniformRandomTrafficPattern(int nodes)
  : RandomTrafficPattern(nodes)
{

}

int UniformRandomTrafficPattern::dest(int source)
{
  assert((source >= 0) && (source < _nodes));
  return RandomInt(_nodes - 1);
}

UniformBackgroundTrafficPattern::UniformBackgroundTrafficPattern(int nodes, vector<int> excluded_nodes)
  : RandomTrafficPattern(nodes)
{
  for(size_t i = 0; i < excluded_nodes.size(); ++i) {
    int const node = excluded_nodes[i];
    assert((node >= 0) && (node < _nodes));
    _excluded.insert(node);
  }
}

int UniformBackgroundTrafficPattern::dest(int source)
{
  assert((source >= 0) && (source < _nodes));

  int result;

  do {
    result = RandomInt(_nodes - 1);
  } while(_excluded.count(result) > 0);

  return result;
}

DiagonalTrafficPattern::DiagonalTrafficPattern(int nodes)
  : RandomTrafficPattern(nodes)
{

}

int DiagonalTrafficPattern::dest(int source)
{
  assert((source >= 0) && (source < _nodes));
  return ((RandomInt(2) == 0) ? ((source + 1) % _nodes) : source);
}

AsymmetricTrafficPattern::AsymmetricTrafficPattern(int nodes)
  : RandomTrafficPattern(nodes)
{

}

int AsymmetricTrafficPattern::dest(int source)
{
  assert((source >= 0) && (source < _nodes));
  int const half = _nodes / 2;
  return (source % half) + (RandomInt(1) ? half : 0);
}

Taper64TrafficPattern::Taper64TrafficPattern(int nodes)
  : RandomTrafficPattern(nodes)
{
  if(nodes != 64) {
    cout << "Error: Tthe Taper64 traffic pattern requires the number of nodes "
	 << "to be exactly 64." << endl;
    exit(-1);
  }
}

int Taper64TrafficPattern::dest(int source)
{
  assert((source >= 0) && (source < _nodes));
  if(RandomInt(1)) {
    return ((64 + source + 8 * (RandomInt(2) - 1) + (RandomInt(2) - 1)) % 64);
  } else {
    return RandomInt(_nodes - 1);
  }
}

BadPermDFlyTrafficPattern::BadPermDFlyTrafficPattern(int nodes, int k, int n)
  : DigitPermutationTrafficPattern(nodes, k, n, 1)
{
  
}

int BadPermDFlyTrafficPattern::dest(int source)
{
  assert((source >= 0) && (source < _nodes));

  int const grp_size_routers = 2 * _k;
  int const grp_size_nodes = grp_size_routers * _k;

  return ((RandomInt(grp_size_nodes - 1) + ((source / grp_size_nodes) + 1) * grp_size_nodes) % _nodes);
}

BadPermYarcTrafficPattern::BadPermYarcTrafficPattern(int nodes, int k, int n, 
						     int xr)
  : DigitPermutationTrafficPattern(nodes, k, n, xr)
{

}

int BadPermYarcTrafficPattern::dest(int source)
{
  assert((source >= 0) && (source < _nodes));
  int const row = source / (_xr * _k);
  return RandomInt((_xr * _k) - 1) * (_xr * _k) + row;
}

HotSpotTrafficPattern::HotSpotTrafficPattern(int nodes, vector<int> hotspots, 
					     vector<int> rates)
  : TrafficPattern(nodes), _hotspots(hotspots), _rates(rates), _max_val(-1)
{
  assert(!_hotspots.empty());
  size_t const size = _hotspots.size();
  _rates.resize(size, _rates.empty() ? 1 : _rates.back());
  for(size_t i = 0; i < size; ++i) {
    int const hotspot = _hotspots[i];
    assert((hotspot >= 0) && (hotspot < _nodes));
    int const rate = _rates[i];
    assert(rate > 0);
    _max_val += rate;
  }
}

int HotSpotTrafficPattern::dest(int source)
{
  assert((source >= 0) && (source < _nodes));

  if(_hotspots.size() == 1) {
    return _hotspots[0];
  }

  int pct = RandomInt(_max_val);

  for(size_t i = 0; i < (_hotspots.size() - 1); ++i) {
    int const limit = _rates[i];
    if(limit > pct) {
      return _hotspots[i];
    } else {
      pct -= limit;
    }
  }
  assert(_rates.back() > pct);
  return _hotspots.back();
}

FixedPairTrafficPattern::FixedPairTrafficPattern(int nodes, int src, int dst)
  : TrafficPattern(nodes), _src(src), _dst(dst)
{
  if((_src < 0) || (_src >= _nodes) || (_dst < 0) || (_dst >= _nodes)) {
    cout << "Error: fixed_pair requires source and destination within [0, "
         << (_nodes - 1) << "]." << endl;
    exit(-1);
  }
}

int FixedPairTrafficPattern::dest(int source)
{
  assert((source >= 0) && (source < _nodes));
  return (source == _src) ? _dst : source;
}

AXI4TrafficPattern::AXI4TrafficPattern(int nodes)
  : TrafficPattern(nodes)
{
}

int AXI4TrafficPattern::dest(int source)
{
  assert((source >= 0) && (source < _nodes));
  // TODO: Implement AXI4 traffic destination generation.
  return source;
}

AXI4RemoteUniformTrafficPattern::AXI4RemoteUniformTrafficPattern(
    int nodes, int num_chiplets, int nodes_per_chiplet)
  : TrafficPattern(nodes), _num_chiplets(num_chiplets),
    _nodes_per_chiplet(nodes_per_chiplet)
{
  if(_num_chiplets <= 1) {
    cout << "Error: axi4_remote_uniform requires more than one chiplet."
         << endl;
    exit(-1);
  }
  if(_nodes_per_chiplet <= 0) {
    cout << "Error: axi4_remote_uniform requires a positive "
         << "nodes_per_chiplet." << endl;
    exit(-1);
  }
  if(_num_chiplets * _nodes_per_chiplet != _nodes) {
    cout << "Error: axi4_remote_uniform expects "
         << "axi4_num_chiplets * axi4_nodes_per_chiplet == total nodes ("
         << _num_chiplets << " * " << _nodes_per_chiplet << " != "
         << _nodes << ")." << endl;
    exit(-1);
  }
}

int AXI4RemoteUniformTrafficPattern::dest(int source)
{
  assert((source >= 0) && (source < _nodes));

  int const src_chiplet = source / _nodes_per_chiplet;
  int dst_chiplet = RandomInt(_num_chiplets - 2);
  if(dst_chiplet >= src_chiplet) {
    ++dst_chiplet;
  }

  int const chiplet_base = dst_chiplet * _nodes_per_chiplet;
  return chiplet_base + RandomInt(_nodes_per_chiplet - 1);
}
