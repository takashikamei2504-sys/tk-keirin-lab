// Unique six-ticket unordered formations. Bit positions index the 84 sorted triples.
#include <array>
#include <iostream>
#include <map>
#include <utility>
using namespace std;
using Bits = pair<unsigned long long,unsigned long long>;
Bits join(Bits x, Bits y) { return {x.first|y.first,x.second|y.second}; }
int main() {
    Bits triple[9][9][9]{};
    int n=0;
    for(int i=0;i<9;i++) for(int j=i+1;j<9;j++) for(int k=j+1;k<9;k++,n++)
        triple[i][j][k]=n<64 ? Bits{1ULL<<n,0} : Bits{0,1ULL<<(n-64)};
    map<Bits,array<int,4>> unique;
    for(int a=1;a<512;a++) for(int b=a;b<512;b++){
        Bits last[9]{}, masks[512]{};
        for(int i=0;i<9;i++) for(int j=i+1;j<9;j++) for(int k=j+1;k<9;k++){
            auto pair_ok=[&](int x,int y){return ((a>>x&1)&&(b>>y&1))||((a>>y&1)&&(b>>x&1));};
            if(pair_ok(i,j)) last[k]=join(last[k],triple[i][j][k]);
            if(pair_ok(i,k)) last[j]=join(last[j],triple[i][j][k]);
            if(pair_ok(j,k)) last[i]=join(last[i],triple[i][j][k]);
        }
        for(int c=1;c<512;c++){
            Bits bits=masks[c]=join(masks[c&(c-1)],last[__builtin_ctz(c)]);
            if(c<b || __builtin_popcountll(bits.first)+__builtin_popcountll(bits.second)!=6) continue;
            array<int,4> label={__builtin_popcount(a)+__builtin_popcount(b)+__builtin_popcount(c),a,b,c};
            auto it=unique.emplace(bits,label).first;
            if(label<it->second)it->second=label;
        }
    }
    for(auto const& entry:unique) {
        const auto& v=entry.second;
        cout<<v[1]<<' '<<v[2]<<' '<<v[3]<<'\n';
    }
}
